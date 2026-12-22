# Analysis Model

The Analysis Model bridges the gap between the real-world domain and the software implementation. It is a layer of abstraction that describes the core concepts and behaviors of the domain and leaves out technological details.

When the team builds an Analysis Model, it gets a structured way to understand and model the domain. As a result, everyone involved has a common language and a shared understanding of the system being built.

## Ubiquitous Language in Action

The Analysis Model is developed collaboratively by domain experts and developers. It is one of the artifacts that make up the ubiquitous language of the domain. The model ensures the business and engineering teams are aligned on the domain's terminology, concepts, and behaviors. In the Analysis Model, the team translates this shared understanding into a technical representation with DDD's tactical patterns (like Aggregates, Entities, Value Objects, and Repositories). The system's design and implementation then follow that representation.

## Standalone and Technology-Agnostic

The Analysis Model should remain independent of implementation aspects such as specific technologies and infrastructure choices. When you describe the essence of the domain and leave out the details of its implementation, the Analysis Model becomes a standalone artifact with several benefits:

- **Flexibility:** The technology landscape is constantly evolving. Keeping the Analysis Model independent allows you to adapt the implementation to new technologies or platforms without altering the core domain understanding.
- **Reusability:** A well-defined Analysis Model becomes a reusable asset. It can be a foundation for building multiple applications within the same domain, even when using different technical stacks.
- **Clear Communication:** The technology-agnostic nature of the model fosters clear communication across the team. Domain experts can focus on discussing business functionalities, while developers translate those functionalities into code. The two groups can talk about the domain without technology-specific jargon.

## Analysis Model vs. Code Model

The analysis model is a conceptual artifact, diagrams, documents, and conversations that capture the team's understanding of the domain. The code model is the working software that implements that understanding in classes, methods, and tests.

In practice, these two models tend to drift apart. Teams create the analysis model at the start of a project and then stop updating it, while the code keeps changing under the pressure of deadlines, new requirements, and technical constraints. Over time, the code model develops its own vocabulary and structure that no longer matches what the domain experts described. The gap becomes a source of bugs, miscommunication, and costly rework.

DDD's central goal is to keep these two models aligned. The code should be a direct expression of the analysis model. When the analysis model changes (because the team learns something new about the domain) the code is refactored to match. When the code reveals that the analysis model was wrong or incomplete, the analysis model is updated. Neither model is disposable; they evolve together.

## How Protean Keeps Them Aligned

Protean's class-based design makes domain elements explicit in code. An aggregate is declared as `class Order(Aggregate)`, a command as `class PlaceOrder(Command)`, an event as `class OrderPlaced(Event)`. These class statements name the elements in the [ubiquitous language](https://docs.proteanhq.com/dev/concepts/foundations/ubiquitous-language/index.md) and make them visible in the codebase. When a domain expert asks "where is the Order aggregate?" a developer can point to a class with that exact name and role.

In-memory adapters enable immediate validation of domain logic without infrastructure dependencies. The analysis model can be expressed as working code and tested against real scenarios the same day it is discussed. With this short feedback loop, you find misunderstandings early, before you add infrastructure code around the domain logic.

When the analysis model evolves (a concept is renamed, split, or restructured) the code is refactored to match. Because domain elements are explicitly declared, the refactoring is mechanical: rename the class, update the class keywords, adjust the references. The cost of keeping the models aligned stays low throughout the life of the project.

## 100% Testable

The Analysis Model should be designed to be testable in isolation from the final software implementation. You can then verify the domain logic in the model early and often, and confirm its integrity and correctness before full-scale development begins.

By keeping the Analysis Model independent of underlying technology, it becomes 100% testable using plain old Python objects. You do not need mocks or dependency injection of external systems, so you can validate domain logic directly with unit tests. You find and fix issues early, which speeds up development. Because domain logic stays separate from infrastructure concerns, the codebase is also easier to maintain.
