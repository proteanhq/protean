"""Enroll a student in a course with a domain service inside a command handler.

Usage:
    from domain_service_flow_in_handler import Course, EnrollStudent, Student, domain

    domain.init(traverse=False)
    with domain.domain_context():
        domain.repository_for(Course).add(
            Course(course_id="C-1", title="Algebra", capacity=30)
        )
        domain.repository_for(Student).add(Student(student_id="S-1", name="Ann"))

        domain.process(EnrollStudent(course_id="C-1", student_id="S-1"))
        # Course C-1 lists S-1, and S-1 lists C-1.
"""

from protean import Domain, current_domain, handle, invariant
from protean.exceptions import ValidationError
from protean.fields import Identifier, Integer, List, String

domain = Domain(__name__)

# Sync processing runs the whole flow in this process. No broker or server is
# needed. The course's unit of work delivers StudentEnrolled on commit.
# ``current_domain.process`` runs the AssignCourse handler immediately. A deployed
# domain keeps both settings asynchronous. The server then delivers the event and the command.
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"


@domain.event(part_of="Course")
class StudentEnrolled:
    """Raised when a course accepts a student."""

    course_id: Identifier(required=True)
    student_id: Identifier(required=True)


@domain.aggregate
class Course:
    """A course with a limited number of seats."""

    course_id: Identifier(identifier=True)
    title: String(required=True, max_length=200)
    capacity: Integer(required=True)
    # The length of the list is the number of seats taken.
    student_ids: List(content_type=String)

    def enroll(self, student_id):
        self.student_ids = [*self.student_ids, student_id]
        self.raise_(StudentEnrolled(course_id=self.course_id, student_id=student_id))


@domain.aggregate
class Student:
    """A student who enrolls in courses."""

    student_id: Identifier(identifier=True)
    name: String(required=True, max_length=100)
    status: String(default="active")
    course_ids: List(content_type=String)

    def assign_course(self, course_id):
        self.course_ids = [*self.course_ids, course_id]


@domain.domain_service(part_of=[Course, Student])
class EnrollStudentService:
    """Enroll a student in a course."""

    def __init__(self, course, student):
        self.course = course
        self.student = student

    @invariant.pre
    def course_must_have_capacity(self):
        if len(self.course.student_ids) >= self.course.capacity:
            raise ValidationError({"_service": ["Course is at full capacity"]})

    @invariant.pre
    def student_must_be_active(self):
        if self.student.status != "active":
            raise ValidationError({"_service": ["Only active students can enroll"]})

    def __call__(self):
        self.course.enroll(self.student.student_id)


@domain.command(part_of="Course")
class EnrollStudent:
    """A request to enroll a student in a course."""

    course_id: Identifier(required=True)
    student_id: Identifier(required=True)


@domain.command(part_of="Student")
class AssignCourse:
    """A request to record a course on a Student."""

    student_id: Identifier(required=True)
    course_id: Identifier(required=True)


@domain.command_handler(part_of=Course)
class CourseCommandHandler:
    """Handles the commands that change a Course."""

    @handle(EnrollStudent)
    def handle_enroll(self, command: EnrollStudent):
        course_repo = current_domain.repository_for(Course)
        course = course_repo.get(command.course_id)
        if command.student_id in course.student_ids:
            # Already enrolled. Enrolling again would take a second seat.
            return
        student = current_domain.repository_for(Student).get(command.student_id)

        EnrollStudentService(course, student)()

        course_repo.add(course)


@domain.command_handler(part_of=Student)
class StudentCommandHandler:
    """Handles the commands that change a Student."""

    @handle(AssignCourse)
    def handle_assign(self, command: AssignCourse):
        repo = current_domain.repository_for(Student)
        student = repo.get(command.student_id)
        if command.course_id in student.course_ids:
            # Already applied. The event handler reissues AssignCourse when
            # StudentEnrolled arrives twice, or late after another enrollment.
            return
        student.assign_course(command.course_id)
        repo.add(student)


@domain.event_handler(part_of=Course)
class AssignEnrolledStudent:
    """Issues AssignCourse to the Student after each enrollment."""

    @handle(StudentEnrolled)
    def on_student_enrolled(self, event: StudentEnrolled):
        current_domain.process(
            AssignCourse(student_id=event.student_id, course_id=event.course_id)
        )
