"""The child-interpreter runner for ``tests/support/snippets.py``.

``argv[1]`` is a JSON file holding the files and their blocks, the per-file
timeout, the hard limit, and the report path. For each file it runs the
non-fragment blocks in order. The blocks run as one module, compiled under a
file name in an empty temporary folder, and a prelude domain rooted at that
folder is bound to ``domain``. Each block that builds a Domain starts a new
module in a new folder. Before that block runs, the child initializes each
Domain built for the earlier module and closes it. After the last block it
initializes each Domain built for the last module, closes any unit of work or
domain context the file left open, closes those domains, and checks that no
non-daemon thread the file started is still running. It records the first
failure (the block's starting line, "init" or "cleanup") and the starting
lines of the blocks it did not run. A file the parent could not prepare
carries an "error" and runs nothing.

The report is a file of JSON lines, written and flushed as the child goes: a
"step" line before each block, the init step and the cleanup step, a
"lingering" line naming the threads a file left running, a "domains" line
naming each Domain built for a file with its root folder, its elements and the
block it was closed before, a "result" line after each file, and a "late" line after the last file naming any thread still
running that no "lingering" line covers. If a file is still running at the hard
limit, a watchdog thread ends the child, and the parent reads which step was
running from the report. After the last file, another watchdog ends a thread
join or an atexit handler that runs past the hard limit. Writing to a file
keeps start-up logging and the blocks' own output out of it.
"""

import builtins
import json
import os
import signal
import sys
import tempfile
import threading
import types

import protean
import protean.fields
from protean.domain import Domain
from protean.utils import class_form
from protean.utils.globals import _domain_context_stack, _uow_context_stack


class SnippetTimeout(BaseException):
    pass


def on_alarm(signum, frame):
    raise SnippetTimeout()


has_alarm = hasattr(signal, "setitimer")

# The first domain a process initializes loads the default adapters, and a
# busy machine can stretch that past a short timeout. Pay it here, before any
# file's timeout starts, so the first file that initializes a domain is not
# charged for it.
warm_up = Domain(name="snippet-runner-warm-up")
warm_up.init(traverse=False)
with warm_up.domain_context():
    warm_up_uow = protean.UnitOfWork()
    warm_up_uow.start()
    warm_up_uow.rollback()
del warm_up, warm_up_uow

# Record every Domain built while a file runs, so the init step reaches a
# Domain that a later block rebinds, deletes or stores out of the namespace.
# Hook ``__new__``, not ``__init__``: ``Domain.__init__`` names an unnamed
# domain after its caller's module, so its caller must stay the block.
built = []


def recording_new(cls, *args, **kwargs):
    instance = object.__new__(cls)
    built.append(instance)
    return instance


Domain.__new__ = recording_new

# A Domain built in a block takes the folder of the block's file name as its
# root, so each module's file name lies in an empty folder of its own. The
# variable would root every Domain at one folder.
os.environ.pop("DOMAIN_ROOT_PATH", None)
roots = tempfile.TemporaryDirectory()


def new_module(index, segment, page_path):
    """Return a fresh module whose file name lies in a new empty folder."""
    # Register the namespace as a real module: code that looks a class's module
    # up in ``sys.modules`` (dataclasses, typing, the class-form registration)
    # must find it.
    module = types.ModuleType(f"_dx_snippet_{index}_{segment}_")
    sys.modules[module.__name__] = module
    folder = tempfile.mkdtemp(dir=roots.name)
    namespace = module.__dict__
    # Keep the page's file name, so a traceback names the page.
    namespace["__file__"] = os.path.join(folder, os.path.basename(page_path))
    namespace["__builtins__"] = builtins
    # ``protean.__all__`` goes last, so a name in both, such as ``ValueObject``,
    # names the element base and not the field.
    for name in protean.fields.__all__:
        namespace[name] = getattr(protean.fields, name)
    for name in protean.__all__:
        namespace[name] = getattr(protean, name)
    # The class form imports the field under this alias, the one ``protean
    # upgrade`` writes, so that ``ValueObject`` stays the element base.
    namespace["ValueObjectField"] = protean.fields.ValueObject
    return namespace


def initialize(domains):
    for candidate in domains:
        if not candidate._closed and has_elements(candidate):
            candidate.init()


# A domain with no elements stays uninitialised, so a block that only shows a
# constructor needs none of the adapters its config names.
def has_elements(candidate):
    if candidate.registry.elements:
        return True
    root = os.path.realpath(candidate.root_path)
    for cls in class_form.folder_candidates():
        path = getattr(sys.modules.get(cls.__module__), "__file__", None)
        if path and os.path.dirname(os.path.realpath(path)) == root:
            return True
    return False


def element_names(candidate):
    return sorted(
        record.cls.__name__
        for records in candidate.registry._elements.values()
        for record in records.values()
    )


# Python 3.14 defers annotations (PEP 649); earlier versions evaluate them
# when the module, function or class is defined. Evaluate the ones a block
# defined right after it runs, so a block that names an undefined type fails
# on every version.
def evaluate_annotations(obj, module):
    if not isinstance(obj, (type, types.FunctionType)) or obj.__module__ != module:
        return
    annotate = getattr(obj, "__annotate__", None)
    if annotate is not None:
        annotate(1)
    if isinstance(obj, type):
        for member in vars(obj).values():
            member = getattr(member, "__func__", member)
            if isinstance(member, property):
                member = member.fget
            if isinstance(member, types.FunctionType):
                evaluate_annotations(member, module)


# The registry keys an element by its qualified name and silently replaces an
# earlier class registered under the same name. Most elements are checked when
# their class body runs, so a block may redefine ``Order`` to show it growing.
# An upcaster is checked only at init, when its chain is built from each
# upcaster's edge: the event it targets and the versions it maps between. A
# block that reuses an upcaster name for a different edge drops the earlier
# edge from that check, so the file fails at that block. Reusing a name for the
# same edge drops nothing init would check, and passes.
class DuplicateElement(Exception):
    pass


def edge(cls):
    meta = cls.meta_
    target = meta.event_type
    return (getattr(target, "__name__", target), meta.from_version, meta.to_version)


def registered():
    records = {}
    for candidate in built:
        upcasters = candidate.registry._elements.get("UPCASTER", {})
        for qualname, record in upcasters.items():
            records[(id(candidate), qualname)] = record.cls
    return records


def check_no_replacement(earlier):
    for key, cls in registered().items():
        if key in earlier and edge(earlier[key]) != edge(cls):
            target, from_version, to_version = edge(earlier[key])
            raise DuplicateElement(
                f"{key[1]} replaces an upcaster of the same name for {target}"
                f" v{from_version} to v{to_version}; give each upcaster its own"
                " class name"
            )


with open(sys.argv[1], encoding="utf-8") as handle:
    job = json.load(handle)
sys.path[:0] = job["pythonpath"]
timeout = job["timeout"]


def emit(record):
    report.write(json.dumps(record) + "\n")
    report.flush()


# A file may push a domain context or open a unit of work and leave it open.
# Close both, so the next file cannot pass by using this file's domain.
# Rolling back and popping through the objects releases any session and runs
# the domain's teardown callbacks. Closing runs under its own timeout, because
# a rollback or a teardown callback is page code and can hang. Return the
# first problem, because the page left something it could not close. Whatever
# a timeout leaves on the stacks is dropped without running more page code.
#
# A rollback or teardown callback is page code, so its failure is read the way
# a block's is: anything it raises, ``SystemExit`` included, is the page's
# failure. Only the runner's own timeout and an interrupt pass through.
def close_one(close):
    try:
        close()
    except (SnippetTimeout, KeyboardInterrupt):
        raise
    except BaseException as exc:
        return f"{type(exc).__name__}: {exc}"
    return None


def close_left_open():
    problem = None
    if has_alarm:
        signal.signal(signal.SIGALRM, on_alarm)
        signal.setitimer(signal.ITIMER_REAL, timeout)
    try:
        while (uow := _uow_context_stack.top) is not None:
            found = close_one(uow.rollback)
            problem = problem or found
            if _uow_context_stack.top is uow:
                _uow_context_stack.pop()
        while (context := _domain_context_stack.top) is not None:
            found = close_one(lambda: context.pop(None))
            problem = problem or found
            # Pop the stack directly only when pop() failed. A context pushed
            # twice is still on top after a clean pop, and popping it through
            # again is what runs its teardown.
            if found is not None and _domain_context_stack.top is context:
                _domain_context_stack.pop()
    except SnippetTimeout:
        problem = problem or f"timed out after {timeout} seconds"
    finally:
        if has_alarm:
            signal.setitimer(signal.ITIMER_REAL, 0)
        while _uow_context_stack.top is not None:
            _uow_context_stack.pop()
        while _domain_context_stack.top is not None:
            _domain_context_stack.pop()
    return problem


def start_watchdog():
    watchdog = threading.Timer(job["hard_timeout"], os._exit, args=(job["stuck_exit"],))
    watchdog.daemon = True
    watchdog.start()
    return watchdog


# Tag each thread with the file whose code started it: the running file when
# the main thread starts it, and the starting thread's file otherwise. A thread
# that a file's thread starts while a later file runs is then still the first
# file's thread.
current_file = None
start_thread = threading.Thread.start


def tagged_start(self):
    parent = threading.current_thread()
    if parent is threading.main_thread():
        self._snippet_file = current_file
    else:
        self._snippet_file = getattr(parent, "_snippet_file", None)
    return start_thread(self)


threading.Thread.start = tagged_start
# Bound once, so a block that replaces threading.enumerate cannot hide a thread.
enumerate_threads = threading.enumerate


def thread_name(thread):
    # A page's Thread subclass may override ``name``.
    try:
        return str(thread.name)
    except Exception:
        return object.__repr__(thread)


def live_threads(label):
    return [
        thread
        for thread in enumerate_threads()
        if getattr(thread, "_snippet_file", None) == label and not thread.daemon
    ]


reported = set()


def end_shutdown():
    # A reported thread that finished before the shutdown hung did not hold it
    # up, so only a reported thread still running here earns the held code. A
    # thread of an unreported file may have started after the "late" check, and
    # nothing else would report it, so it rules the held code out.
    files = {
        getattr(thread, "_snippet_file", None)
        for thread in enumerate_threads()
        if not thread.daemon
    }
    files.discard(None)
    held = bool(files) and files <= reported
    os._exit(job["held_exit"] if held else job["shutdown_exit"])


try:
    with open(job["report"], "a", encoding="utf-8") as report:
        for index, item in enumerate(job["files"], start=job["first_index"]):
            label = item["file"]
            blocks = [b for b in item["blocks"] if not b["fragment"]]
            if item.get("error"):
                emit(
                    {
                        "result": {
                            "file": label,
                            "failure": item["error"],
                            "not_run": [b["line"] for b in blocks],
                        }
                    }
                )
                continue
            namespace = new_module(index, 0, item["path"])
            built.clear()
            current_file = None
            # The prelude domain is the domain of the blocks before the first
            # block that builds a Domain.
            namespace["domain"] = Domain(
                name=f"Snippet{index}",
                root_path=os.path.dirname(namespace["__file__"]),
            )
            # The Domains built for the running module, and the line of the
            # block each closed Domain was closed before.
            segment = 0
            open_domains = 0
            closed_before = {}
            # Set after the prelude's Domain, so a thread that building it starts is
            # not the page's.
            current_file = label
            failure = None
            not_run = []
            step = None
            watchdog = start_watchdog()
            if has_alarm:
                # A block may replace the handler; put it back for every file.
                signal.signal(signal.SIGALRM, on_alarm)
                signal.setitimer(signal.ITIMER_REAL, timeout)
            try:
                try:
                    try:
                        for position, block in enumerate(blocks):
                            if block["builds_domain"]:
                                step = "init"
                                not_run = [b["line"] for b in blocks[position:]]
                                emit({"step": step, "not_run": not_run})
                                earlier = built[open_domains:]
                                try:
                                    initialize(earlier)
                                finally:
                                    for candidate in earlier:
                                        closed_before[id(candidate)] = block["line"]
                                        candidate.close()
                                open_domains = len(built)
                                segment += 1
                                namespace = new_module(index, segment, item["path"])
                            step = f"line {block['line']}"
                            not_run = [b["line"] for b in blocks[position + 1 :]]
                            emit({"step": step, "not_run": not_run})
                            padded = "\n" * (block["line"] - 1) + block["source"]
                            before = {
                                key: id(value) for key, value in namespace.items()
                            }
                            earlier = registered()
                            exec(
                                compile(padded, namespace["__file__"], "exec"),
                                namespace,
                            )
                            check_no_replacement(earlier)
                            annotate = namespace.pop("__annotate__", None)
                            if annotate is not None:
                                annotate(1)
                            for key, value in list(namespace.items()):
                                if before.get(key) != id(value):
                                    evaluate_annotations(value, namespace["__name__"])
                        not_run = []
                        step = "init"
                        emit({"step": step, "not_run": not_run})
                        initialize(built[open_domains:])
                    finally:
                        if has_alarm:
                            signal.setitimer(signal.ITIMER_REAL, 0)
                except SnippetTimeout:
                    failure = f"{step}: timed out after {timeout} seconds"
                except KeyboardInterrupt:
                    raise
                except BaseException as exc:
                    failure = f"{step}: {type(exc).__name__}: {exc}"
                if failure is None:
                    not_run = []
                # Closing gets its own hard limit, so a page whose block ran to the
                # timeout still has the full limit to close what it left open. A close
                # that ignores the timeout stops there, reported as the cleanup step.
                watchdog.cancel()
                watchdog = start_watchdog()
                emit({"step": "cleanup", "not_run": not_run})
                problem = close_left_open()
                for candidate in built[open_domains:]:
                    found = close_one(candidate.close)
                    problem = problem or found
                if failure is None and problem is not None:
                    failure = "cleanup: " + problem
                emit(
                    {
                        "domains": {
                            "file": label,
                            "domains": [
                                {
                                    "name": candidate.name,
                                    "root": candidate.root_path,
                                    "elements": element_names(candidate),
                                    "closed_before": closed_before.get(id(candidate)),
                                }
                                for candidate in built
                            ],
                        }
                    }
                )
                # Checked after closing, because a teardown callback may join a
                # thread the page started.
                lingering = [thread_name(thread) for thread in live_threads(label)]
                if lingering:
                    # A live non-daemon thread holds up the child's exit whatever the
                    # page's reported failure is, so the report records it even when
                    # a block failed first.
                    emit({"lingering": lingering})
                    reported.add(label)
                    if failure is None:
                        failure = "cleanup: " + "; ".join(
                            f"thread {name} is still running" for name in lingering
                        )
            finally:
                watchdog.cancel()
            emit({"result": {"file": label, "failure": failure, "not_run": not_run}})

        # A thread a file's thread started after that file's cleanup check, still
        # running now, holds up the exit as well.
        late = [
            f"{thread._snippet_file}: thread {thread_name(thread)}"
            for thread in enumerate_threads()
            if getattr(thread, "_snippet_file", None) not in (None, *reported)
            and not thread.daemon
        ]
        if late:
            emit({"late": late})
finally:
    # Interpreter shutdown joins every non-daemon thread and then runs the
    # atexit handlers. A daemon thread keeps running during both, so this
    # timer ends a thread join or an atexit handler that never finishes. It
    # starts here even when the loop above raised, because a thread a page
    # left running would otherwise hold the child until the outer timeout.
    shutdown_watchdog = threading.Timer(job["hard_timeout"], end_shutdown)
    shutdown_watchdog.daemon = True
    shutdown_watchdog.start()
