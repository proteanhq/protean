# Quickstart

Build your first Protean domain in a few minutes. You will model a blog `Post`: a command publishes a post, an event handler reacts to the publish, a projector keeps a read-optimized feed, and you query that feed to read the post back. Everything runs in-memory, with no infrastructure to set up.

## Prerequisites

- Python 3.12+
- Protean installed ([Installation](https://docs.proteanhq.com/dev/guides/getting-started/installation/index.md))

## Create a domain

Every Protean application starts with a `Domain`, the registry that holds your domain elements.

Create a new, empty folder for this sample with `mkdir blog`, then run `cd blog`. A folder belongs to one domain, subfolders included, so each domain's files need their own folder.

In the new folder, create a file called `blog.py` and add:

```
from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    Projection,
    Projector,
    current_domain,
    handle,
    on,
)
from protean.fields import Identifier, String, Text

domain = Domain()
```

Protean ships in-memory adapters for databases, brokers, and event stores, so you can write your domain logic before you pick any infrastructure.

## Define an aggregate

Aggregates are the core building blocks. They hold state and enforce business rules.

Here is the `Post`:

```
class Post(Aggregate):
    title: String(max_length=100, required=True)
    body: Text(required=True)
    status: String(max_length=20, default="DRAFT")

    def publish(self):
        self.status = "PUBLISHED"
        self.raise_(PostPublished(post_id=self.id, title=self.title))
```

`String` and `Text` are fields. They declare the aggregate's data and validate it with options like `max_length` and `required`. The `publish()` method changes the post's status and raises an event to record what happened.

## Define an event

Events record things that happened. They are named in the past tense and are raised from inside aggregates:

```
class PostPublished(Event, part_of=Post):
    post_id: Identifier(required=True)
    title: String(required=True)
```

The `part_of` option connects the event to its aggregate. `PostPublished` carries the post's id and title, the facts a reader of the event needs.

## Define a command and handler

Commands carry the intent to change state. They are named as imperative verbs. A command handler receives the command and makes the change:

```
class PublishPost(Command, part_of=Post):
    title: String(max_length=100, required=True)
    body: Text(required=True)


class PostCommandHandler(CommandHandler, part_of=Post):
    @handle(PublishPost)
    def publish_post(self, command: PublishPost):
        post = Post(title=command.title, body=command.body)
        post.publish()
        current_domain.repository_for(Post).add(post)
        return post.id
```

`PostCommandHandler` creates a `Post` from the command, calls `publish()`, and saves it through the repository. Protean wraps each handler method in a transaction. `domain.process()` routes a `PublishPost` command to `PostCommandHandler`.

## React to events

An event handler runs after an event, for side effects like sending a notification or updating another part of the system:

```
class PostEventHandler(EventHandler, part_of=Post):
    @handle(PostPublished)
    def announce(self, event: PostPublished):
        print(f"Event handled: post published ({event.title})")
```

`PostEventHandler` prints a line when a post is published. It is decoupled from the aggregate that raised the event. In production it runs asynchronously through the [Protean server](https://docs.proteanhq.com/dev/concepts/async-processing/index.md).

## Build a read model

A projection is a read-optimized view, kept current by a projector that reacts to events:

```
class PublishedPostsFeed(Projection):
    """A read-optimized feed of published posts."""

    post_id: Identifier(identifier=True, required=True)
    title: String(max_length=100, required=True)


class PublishedPostsFeedProjector(
    Projector,
    projector_for=PublishedPostsFeed,
    aggregates=[Post],
):
    """Maintains the PublishedPostsFeed projection from Post events."""

    @on(PostPublished)
    def on_post_published(self, event: PostPublished):
        feed_entry = PublishedPostsFeed(post_id=event.post_id, title=event.title)
        current_domain.repository_for(PublishedPostsFeed).add(feed_entry)
```

`PublishedPostsFeed` holds one row per published post. The projector listens for `PostPublished` and adds a row, so a query against the feed returns published posts without loading the `Post` aggregate.

## Put it all together

Initialize the domain and run every step, from the command to the query. The command publishes a post, and the last lines query the feed and print what the projector recorded:

```
if __name__ == "__main__":
    domain.config["command_processing"] = "sync"
    domain.config["event_processing"] = "sync"
    domain.config["logging"]["access"]["scope"] = "server"

    domain.init()

    with domain.domain_context():
        # Write: publish a post through the command.
        post_id = domain.process(
            PublishPost(title="Hello, Protean!", body="My first published post.")
        )
        post = domain.repository_for(Post).get(post_id)
        print(f"Post created: {post.title} (status: {post.status})")

        # Read: the projector has already filled the feed inline.
        feed = domain.view_for(PublishedPostsFeed).query.all()
        print(f"Published posts feed: {feed.total} row(s)")
        for entry in feed.items:
            print(f"  - {entry.title}")
```

With the two `"sync"` lines, `domain.process()` runs the command handler, the event handlers and the projector before it returns. The default is `"async"`. In async mode, Protean stores the command in the [event store](https://docs.proteanhq.com/dev/glossary/#event-store), and the [Protean server](https://docs.proteanhq.com/dev/concepts/async-processing/index.md) handles it later. This script runs no server. Without the two lines, the command handler never runs, and `repository_for(Post).get()` raises `ObjectNotFoundError`.

By default, Protean logs one access line at `INFO` when a command handler, an event handler or a projector completes in time. The `scope` line turns off those `INFO` lines in this script. A slow or failed run still logs a line.

Run it:

```
$ python blog.py
Event handled: post published (Hello, Protean!)
Post created: Hello, Protean! (status: PUBLISHED)
Published posts feed: 1 row(s)
  - Hello, Protean!
```

## What just happened?

Here is the flow that Protean ran for you:

1. `domain.process()` routes the `PublishPost` command to `PostCommandHandler`.
1. The handler creates a `Post`, calls `publish()`, which changes the status and raises a `PostPublished` event, and persists the post.
1. On commit, `PostPublished` reaches `PostEventHandler`, which prints the announcement. The event also reaches `PublishedPostsFeedProjector`, which adds a row to `PublishedPostsFeed`.
1. You query `PublishedPostsFeed` and get the published post back.

All of this runs in-memory, with no database, message broker, or event store. When you are ready for production, swap in real adapters with [configuration](https://docs.proteanhq.com/dev/reference/configuration/index.md).

## Full source

Here is the complete example in a single file:

```
from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    Projection,
    Projector,
    current_domain,
    handle,
    on,
)
from protean.fields import Identifier, String, Text

domain = Domain()


class Post(Aggregate):
    title: String(max_length=100, required=True)
    body: Text(required=True)
    status: String(max_length=20, default="DRAFT")

    def publish(self):
        self.status = "PUBLISHED"
        self.raise_(PostPublished(post_id=self.id, title=self.title))


class PostPublished(Event, part_of=Post):
    post_id: Identifier(required=True)
    title: String(required=True)


class PublishPost(Command, part_of=Post):
    title: String(max_length=100, required=True)
    body: Text(required=True)


class PostCommandHandler(CommandHandler, part_of=Post):
    @handle(PublishPost)
    def publish_post(self, command: PublishPost):
        post = Post(title=command.title, body=command.body)
        post.publish()
        current_domain.repository_for(Post).add(post)
        return post.id


class PostEventHandler(EventHandler, part_of=Post):
    @handle(PostPublished)
    def announce(self, event: PostPublished):
        print(f"Event handled: post published ({event.title})")


class PublishedPostsFeed(Projection):
    """A read-optimized feed of published posts."""

    post_id: Identifier(identifier=True, required=True)
    title: String(max_length=100, required=True)


class PublishedPostsFeedProjector(
    Projector,
    projector_for=PublishedPostsFeed,
    aggregates=[Post],
):
    """Maintains the PublishedPostsFeed projection from Post events."""

    @on(PostPublished)
    def on_post_published(self, event: PostPublished):
        feed_entry = PublishedPostsFeed(post_id=event.post_id, title=event.title)
        current_domain.repository_for(PublishedPostsFeed).add(feed_entry)


if __name__ == "__main__":
    domain.config["command_processing"] = "sync"
    domain.config["event_processing"] = "sync"
    domain.config["logging"]["access"]["scope"] = "server"

    domain.init()

    with domain.domain_context():
        # Write: publish a post through the command.
        post_id = domain.process(
            PublishPost(title="Hello, Protean!", body="My first published post.")
        )
        post = domain.repository_for(Post).get(post_id)
        print(f"Post created: {post.title} (status: {post.status})")

        # Read: the projector has already filled the feed inline.
        feed = domain.view_for(PublishedPostsFeed).query.all()
        print(f"Published posts feed: {feed.total} row(s)")
        for entry in feed.items:
            print(f"  - {entry.title}")
```

## Where to go next

Run `cd ..` to leave the `blog` folder before you start another sample.

- [Bookshelf tutorial](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/index.md): build Bookshelf, an online bookstore, step by step, with persistence, an API, async processing and tests.
- [Reference application](https://github.com/proteanhq/protean/tree/main/examples/reference_app): the same blog domain running behind a FastAPI app. Clone it and run it to see the pieces wired together.
- [ShopStream](https://github.com/proteanhq/shopstream): a larger, multi-context example built with Protean.
- [Set Up the Domain](https://docs.proteanhq.com/dev/guides/compose-a-domain/index.md): Learn about domain registration, initialization, and activation in depth.
- [Define Domain Elements](https://docs.proteanhq.com/dev/guides/domain-definition/index.md): Explore aggregates, entities, value objects, and fields.
- [Add Rules and Behavior](https://docs.proteanhq.com/dev/guides/domain-behavior/index.md): Add validations, invariants, and domain services.
- [Configuration](https://docs.proteanhq.com/dev/reference/configuration/index.md): Connect real databases, brokers, and event stores.
