# Choosing an Aggregate's Storage

Each aggregate in a Protean domain stores its state in one of two ways. A state-stored aggregate saves its current state. An event-sourced aggregate saves the events that produced its state and rebuilds the state by replaying them. Requests reach either kind through application services or commands, and projections can serve reads for either kind.

One storage choice across a domain keeps the model consistent and easier to reason about. In practice, different aggregates within the same domain often have different characteristics and requirements, and forcing one choice onto every aggregate creates its own burden. Choosing the storage for each aggregate is one of the most important decisions you'll make for your domain model.

For each aggregate, weigh its technical requirements against practical constraints with the criteria below.

## Decision Framework

### Storage Selection Criteria

Use this rubric to evaluate each aggregate in your domain:

| Criterion                  | State-stored                 | Event-sourced                       |
| -------------------------- | ---------------------------- | ----------------------------------- |
| **Audit Requirements**     | Basic logging sufficient     | Complete audit trail required       |
| **Temporal Queries**       | Current state queries only   | Need "as of time T" queries         |
| **State Transitions**      | Simple CRUD operations       | Complex multi-step workflows        |
| **External Integration**   | Occasional event publication | Events as primary integration       |
| **Team Expertise**         | Standard development skills  | Event modeling expertise available  |
| **Operational Complexity** | Standard database operations | Event store + projection management |

### Decision Matrix

Choose **Event Sourcing** when an aggregate meets **2 or more** of these criteria:

1. **Strong auditability required**: Regulatory compliance, financial transactions, or business processes requiring complete traceability
1. **Temporal analysis needed**: Historical reporting, state reconstruction, or "what-if" scenario modeling
1. **Complex state transitions**: Multi-step workflows with intricate business rules and invariants
1. **Event-driven integration**: Other bounded contexts consume domain events as their primary data source
1. **Team readiness**: Development team understands event modeling and operations team can support event stores

Keep the aggregate **state-stored** when:

- Fewer than 2 Event Sourcing criteria are met
- Aggregate has simple state management needs
- Team or operational constraints favor traditional approaches
- Performance requirements favor direct state access

### Migration Strategies

**From state-stored to event-sourced**:

1. Pause writes temporarily
1. Export current state as synthetic "Imported" event
1. Resume with normal event capturing
1. Update projections to handle synthetic events

**From event-sourced to state-stored**:

1. Create snapshot from current projection
1. Switch to state-based storage
1. Continue event publication via outbox
1. Archive event stream

## Common Pitfalls

### Anti-Patterns to Avoid

**Never mix storage within a single aggregate**: Choose one storage per aggregate and apply it consistently throughout that aggregate's lifecycle.

**Avoid architectural drift**: Hold regular architecture reviews to check that storage choices still fit evolving business needs.
