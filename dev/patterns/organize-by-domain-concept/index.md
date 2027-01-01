# Organize by Domain Concept

## The Problem

A flat folder of fourteen files communicates nothing about the domain:

```
src/identity/customer/
├── __init__.py
├── account.py
├── addresses.py
├── api.py
├── commands.py
├── customer_address_book_projector.py
├── customer_lookup_projector.py
├── customer_profile_projector.py
├── customer.py
├── customers_by_tier_projector.py
├── events.py
├── profile.py
├── registration.py
└── tier.py
```

This structure has three problems:

1. **No narrative**: An alphabetically sorted list of files communicates nothing about the domain. In the listing, the aggregate root (`customer.py`) looks no more important than a projector file. There is no hierarchy of importance.
1. **Write and read sides entangled**: Projector files (read-side concerns) are in the same folder as the aggregate and its capabilities (write-side concerns). Query-side plumbing pollutes the domain story.
1. **Scattered workflows**: To work on address management, a developer touches five files: `addresses.py` for the handler, `commands.py` to find the relevant commands among many others, `events.py` to find the relevant events, `customer.py` for aggregate methods, and `customer_address_book_projector.py` for the read model. One capability, five locations.

The classic layered alternative (splitting code into `domain/`, `application/`, `infrastructure/`) is even worse. To understand a single feature, you fish through three separate subtrees. The folder names describe the framework's layers instead of the business.

## The Pattern

**The folder tree owns the "what" (domain concepts). The framework owns the "which kind" (layer, side, boundary).**

Organize your codebase so that the directory tree reads like the table of contents of a book about your business. When a newcomer opens a domain folder, they should immediately understand what the system *does*, not what technologies it uses. Every folder and top-level file should be something you'd explain to a product manager.

To organize code by domain concept, you resolve three cross-cutting tensions:

### Domain Model vs. Application vs. Infrastructure

The framework carries layer metadata. The folder structure doesn't need to.

When a class declares `CommandHandler` as its base, Protean knows that's application layer. When a class declares `Aggregate` as its base, Protean knows that's domain model. The class statement carries this information so the folder structure doesn't have to repeat it.

Infrastructure concerns that are truly external (API endpoints, configuration) live as top-level files within the bounded context, visible as scaffolding rather than buried in a junk drawer.

### Write vs. Read (CQRS)

Projections live in their own top-level folder within the bounded context, not nested inside aggregates.

Projections serve business questions. They *happen* to source data from aggregates, but they're organized by the question they answer, not by where their data comes from. An address book exists because the support team needs to look up where customers live, not because the Customer aggregate decided to project itself.

Placing projections at the domain level also helps as the domain grows. When a projection later draws from multiple aggregates, its folder already belongs to no single aggregate.

### External vs. Internal (Hexagonal)

External adapters live at the domain boundary level, not inside aggregates.

A single API endpoint often orchestrates across multiple aggregates. Placing `api.py` at the domain level keeps aggregate folders purely about domain behavior and allows APIs to naturally span multiple aggregates as the domain grows.

## How Protean Supports It

Protean's class statement is the enabler. Every element declares its architectural role through the base it declares (`Aggregate`, `CommandHandler`, `Projection`, `Repository`). As a result, the framework holds the architectural metadata that traditional codebases encode through folder structure. This frees you to organize by domain concept instead.

Protean's auto-discovery scans all Python files in the domain's `root_path` recursively. The scan does not depend on *where* you place files. It discovers elements by their class statements. This means structural decisions are purely for developer ergonomics, not framework requirements.

The `protean new` command scaffolds projects that follow these principles from day one: aggregates as top-level folders, projections at the domain level, and shared vocabulary in its own folder.

## Applying the Pattern

### Aggregates Are Top-Level Folders

Each aggregate within a bounded context is a folder at the top level. These are names someone in the business would recognize:

```
src/identity/
├── customer/          # First aggregate
├── organization/      # Second aggregate
└── ...
```

### Capability Files Colocate Commands with Their Handlers

Each capability file contains both the command definitions and the handler for that capability. One concept, one file. Here the `addresses.py` capability file sits next to the `Customer` aggregate it changes:

```
src/identity/
├── __init__.py        # The domain
├── identities.py      # The identity types
└── customer/
    ├── customer.py    # The aggregate
    └── addresses.py   # A capability
```

`identities.py` holds the types of the customer's and the address's identities, which the aggregate and the commands both use:

```
# fragment
type CustomerId = str
type AddressId = str
```

`customer/customer.py` holds the aggregate:

```
# fragment
from identity import domain
from identity.identities import AddressId, CustomerId

from protean import Aggregate, Entity
from protean.exceptions import ObjectNotFoundError
from protean.fields import auto, field


class Address(Entity, part_of="Customer"):
    address_id: AddressId = auto(identifier=True)
    street: str
    city: str


domain.register(Address)


class Customer(Aggregate):
    customer_id: CustomerId = auto(identifier=True)
    name: str
    addresses: list[Address] = field(default_factory=list)
    default_address_id: AddressId | None = None

    def add_address(self, street, city):
        self.addresses.append(Address(street=street, city=city))

    def remove_address(self, address_id):
        address = next((c for c in self.addresses if c.address_id == address_id), None)
        if address is None:
            raise ObjectNotFoundError("No linked entities matching criteria found")
        self.addresses.remove(address)
        if self.default_address_id == address_id:
            self.default_address_id = None

    def set_default_address(self, address_id):
        if not any(address.address_id == address_id for address in self.addresses):
            raise ObjectNotFoundError("No linked entities matching criteria found")
        self.default_address_id = address_id


domain.register(Customer)
```

`customer/addresses.py` holds the commands and the handler for managing addresses:

```
# fragment
from identity import domain
from identity.customer.customer import Customer
from identity.identities import AddressId, CustomerId

from protean import Command, CommandHandler, handle
from protean.utils.globals import current_domain


class AddAddress(Command, part_of=Customer):
    customer_id: CustomerId
    street: str
    city: str


domain.register(AddAddress)


class RemoveAddress(Command, part_of=Customer):
    customer_id: CustomerId
    address_id: AddressId


domain.register(RemoveAddress)


class SetDefaultAddress(Command, part_of=Customer):
    customer_id: CustomerId
    address_id: AddressId


domain.register(SetDefaultAddress)


class ManageAddressesHandler(CommandHandler, part_of=Customer):
    @handle(AddAddress)
    def add_address(self, command):
        repo = current_domain.repository_for(Customer)
        customer = repo.get(command.customer_id)
        customer.add_address(command.street, command.city)
        repo.add(customer)

    @handle(RemoveAddress)
    def remove_address(self, command):
        repo = current_domain.repository_for(Customer)
        customer = repo.get(command.customer_id)
        customer.remove_address(command.address_id)
        repo.add(customer)

    @handle(SetDefaultAddress)
    def set_default_address(self, command):
        repo = current_domain.repository_for(Customer)
        customer = repo.get(command.customer_id)
        customer.set_default_address(command.address_id)
        repo.add(customer)


domain.register(ManageAddressesHandler)
```

This optimizes for the most common developer workflow: understanding or modifying a single capability. You do not hunt through shared grab-bag files.

### Events Stay Separate

This layout places commands and events differently, because they play different architectural roles:

- **Commands flow inward** toward a specific capability. `AddAddress` only makes sense in the context of address management. It colocates with its handler.
- **Events radiate outward** to many consumers. `AddressAdded` originates from the Customer aggregate but is consumed by projectors, notification services, analytics pipelines, and potentially other domains entirely.

`events.py` is the aggregate's **output contract**: a complete list of every event the aggregate raises. When building a new projector or integration, a developer scans `events.py` to discover what they can react to. This is a different workflow from "build the address feature."

Events must also remain separate for a mechanical reason: the aggregate imports them, because it raises them. If you placed them inside capability files, you would create circular imports: the capability handler imports the aggregate, and the aggregate would import events from the capability file.

### Projections Get Their Own Folder

Projections live in a `projections/` folder at the bounded context level. Each file contains both the projection (read model definition) and the projector (event handler that builds it). One business question, one file:

```
├── projections/
│   ├── customer_card.py        # Snapshot of a customer
│   ├── customer_lookup.py      # Find a customer by email
│   ├── address_book.py         # Where do they live?
│   └── customer_segments.py    # Distribution by tier
```

Projection files are named for the **business question they answer** rather than mirroring write-side structure. `customer_lookup.py`, not `customer_lookup_projector.py`.

### Shared Domain Vocabulary Gets Its Own Folder

Value objects that don't belong to any single aggregate (Email, Phone, and similar cross-cutting domain vocabulary) live in a `shared/` folder at the bounded context level:

```
└── shared/
    ├── email.py
    └── phone.py
```

### The Complete Structure

```
src/identity/                              # Bounded context
│
├── domain.py                              # What is this bounded context
├── api.py                                 # How the outside world talks to it
│
├── customer/                              # The central concept
│   ├── customer.py                        #   Model + entities + VOs
│   ├── events.py                          #   What Customer announces
│   ├── registration.py                    #   How customers join
│   ├── profile.py                         #   Managing who they are
│   ├── addresses.py                       #   Where they live/ship to
│   ├── account.py                         #   Account lifecycle
│   └── tier.py                            #   Loyalty program
│
├── projections/                           # How we query customers
│   ├── customer_card.py                   #   Snapshot of a customer
│   ├── customer_lookup.py                 #   Find a customer by email
│   ├── address_book.py                    #   Where do they live?
│   └── customer_segments.py              #   Distribution by tier
│
└── shared/                                # Domain vocabulary
    ├── email.py
    └── phone.py
```

A newcomer opens `src/identity/` and understands:

> "The Identity domain is defined in `domain.py` and exposes an `api`. It centers on the **Customer** aggregate: customers register, manage their profiles, have addresses, go through account lifecycle, and participate in a loyalty program. The domain answers queries through **projections**: customer snapshots, lookups, address books, and segment distributions. It has **shared** vocabulary for email and phone."

### How It Scales

When you add a second aggregate (for example, Organization), you add its folder and do not reorganize the existing ones:

```
src/identity/
├── domain.py
├── api.py
│
├── customer/                              # First aggregate
│   └── ...
│
├── organization/                          # Second aggregate — same pattern
│   ├── organization.py
│   ├── events.py
│   ├── enrollment.py
│   └── membership.py
│
├── projections/                           # Can now span both aggregates
│   ├── customer_card.py
│   ├── customer_lookup.py
│   ├── address_book.py
│   ├── customer_segments.py
│   ├── org_directory.py
│   └── member_roster.py                   # Draws from Customer + Organization
│
└── shared/
    ├── email.py
    └── phone.py
```

The new aggregate gets its own top-level folder. Projections that span Customer and Organization already have a folder: `projections/`.

## Anti-Patterns

### Layered folders that hide the domain

```
# Anti-pattern: organizing by technical layer
src/identity/
├── domain/
│   ├── customer.py
│   └── organization.py
├── application/
│   ├── customer_commands.py
│   └── organization_commands.py
└── infrastructure/
    ├── customer_repository.py
    └── api.py
```

To understand customer address management, you open three folders. The folder names describe the framework's layers. The class statement already carries this layer information. The structure doesn't need to repeat it.

### Grab-bag files

```
# Anti-pattern: all commands in one file
customer/
├── commands.py        # 15 commands for 5 different capabilities
├── handlers.py        # 15 handlers, one per command
└── events.py
```

`commands.py` becomes a grab bag that grows unbounded. Splitting by capability (`addresses.py`, `profile.py`, `tier.py`) keeps each file focused and navigable.

### Projections nested inside aggregates

```
# Anti-pattern: projections as aggregate internals
customer/
├── customer.py
├── events.py
├── customer_lookup_projector.py
├── customer_card_projector.py
└── address_book_projector.py
```

This layout mixes read concerns and write concerns in one folder. Projections serve business questions. They belong at the domain level where they can naturally span multiple aggregates.

## When Not to Use

**Small domains.** If your bounded context has a single aggregate with two or three capabilities, a flat file structure is fine. When the total file count is under six, don't create folders for organizational purity.

**Prototyping.** During the earliest exploration, a single file with everything is acceptable. You add structure as the domain becomes clearer. Don't let premature organization slow down domain discovery.

## Litmus Tests

Use the four tests below to check structure decisions as the domain grows:

| Test                       | Question                                                                                                                                                                                                  |
| -------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Table of contents**      | Every folder and top-level file should be nameable as something you'd explain to a product manager. If a name requires a parenthetical technical explanation, it fails.                                   |
| **Possessive**             | If a concept naturally belongs to something else ("a customer's profile"), it's a file inside that folder. If it has its own lifecycle or serves its own audience, it's its own folder or top-level file. |
| **One concept, one place** | To understand address management, you open one file. To understand the aggregate's event contract, you open one file. To understand a read model, you open one file.                                      |
| **Framework carries it**   | If a structural decision exists only to communicate technical layer information, ask whether Protean's type system already carries that information. If it does, the structure doesn't need to repeat it. |

## Summary

| Aspect                  | Guidance                                                                                               |
| ----------------------- | ------------------------------------------------------------------------------------------------------ |
| **Governing principle** | Folder tree owns the "what" (domain concepts); framework owns the "which kind" (layer, side, boundary) |
| **Aggregates**          | Top-level folders within the bounded context                                                           |
| **Capabilities**        | One file per capability, colocating commands and their handler                                         |
| **Events**              | Separate `events.py` per aggregate, the output contract                                                |
| **Projections**         | Own folder at domain level, named by business question                                                 |
| **Shared vocabulary**   | Own folder for cross-aggregate value objects                                                           |
| **API / external**      | Top-level file at domain level, not inside aggregates                                                  |
| **Infrastructure**      | Emerges as a folder only when needed, not created preemptively                                         |

______________________________________________________________________

Related reading

**Concepts:**

- [Aggregates](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/index.md): Aggregates as conceptual wholes.

**Guides:**

- [Compose a Domain](https://docs.proteanhq.com/dev/guides/compose-a-domain/index.md): Registering and organizing domain elements.
- [CLI: new](https://docs.proteanhq.com/dev/reference/cli/project/new/index.md): Scaffolding a new project with domain-oriented structure.
