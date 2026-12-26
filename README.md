# Protean

**Protean** is an opinionated Python framework for building event-driven applications with Domain-Driven Design — aggregates, CQRS, and event sourcing are first-class, and your domain logic stays independent of the database, broker, and API you run it on.

[![Python](https://img.shields.io/pypi/pyversions/protean?label=Python)](https://github.com/proteanhq/protean/)
[![Release](https://img.shields.io/pypi/v/protean?label=Release&style=flat-square)](https://pypi.org/project/protean/)
[![Build Status](https://github.com/proteanhq/protean/actions/workflows/ci.yml/badge.svg)](https://github.com/proteanhq/protean/actions/workflows/ci.yml)
[![Coverage](https://codecov.io/gh/proteanhq/protean/graph/badge.svg?token=0sFuFdLBOx)](https://codecov.io/gh/proteanhq/protean)
[![Tests](https://img.shields.io/badge/tests-20%2C000%2B-brightgreen)](https://docs.proteanhq.com/community/quality/)
[![Maintainability](https://img.shields.io/badge/maintainability-A-brightgreen)](https://docs.proteanhq.com/community/quality/)

**🗺️ Roadmap:** [where Protean is headed next](https://github.com/proteanhq/protean/discussions/1356), and the [current milestone](https://github.com/proteanhq/protean/milestones) for the issue-by-issue detail.

## Installation

Protean is available on PyPI:

```console
$ pip install protean
```

Protean officially supports Python 3.12+.

## Quick Start

A command flows to its handler, the aggregate raises an event, an event
handler reacts, and a projector keeps a read-optimized feed in sync, all
wired by the domain, independent of infrastructure:

```python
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

## Reference application

For a fuller picture, [`examples/reference_app/`](examples/reference_app/) runs
the same blog domain behind a FastAPI app. See
[`app/README.md`](examples/reference_app/app/README.md) for setup and the
routes it exposes.

For a larger, multi-context example, see
[proteanhq/shopstream](https://github.com/proteanhq/shopstream), a shopping
platform built with Protean.

## Documentation

Online docs are available at [https://docs.proteanhq.com](https://docs.proteanhq.com).

### Versioning

Protean does not use strict semantic versioning. The promise is:
**Code that runs warning-free on 1.N runs unmodified on 1.N+1.** A deprecated
API keeps working, with a warning, for at least two minor releases. The warning
names the release that removes the API, so you can turn "will this upgrade break
us?" into a test run. The promise applies from 1.0. Before 1.0, a minor release
may also change a Stable API without a deprecation period, and a patch release
may carry a defect fix that changes documented behavior. The migration guide for
that minor lists each such change and its fix.
See the [versioning policy](https://docs.proteanhq.com/reference/versioning-policy/)
for the full contract.

## Quality

Every pull request runs the in-memory core suite on Python 3.12, 3.13, 3.14 and 3.15. It also runs the PostgreSQL and Redis adapters and each adapter it changes, on Python 3.15. A push to `main` runs every [CI backing service](https://docs.proteanhq.com/community/quality/#at-a-glance) on Python 3.15, and the nightly run covers them on every version.

| Metric | Value |
|---|---|
| Tests | 20,000+ ([quality report](https://docs.proteanhq.com/community/quality/)) |
| Linting | Zero violations (Ruff) |
| Complexity | Avg 3.38 cyclomatic (A grade) |
| Maintainability | A rank (95% of files) |
| CI Matrix | Python 3.12-3.15; PostgreSQL and Redis on every PR, changed adapters per PR, full matrix nightly |

See the full [Quality Report](https://docs.proteanhq.com/community/quality/) for details.

## Contributing

> **Note**: Protean framework is not associated or related to [Protean eGov Technologies](https://www.proteantech.in/) or [Code for Gov Tech](https://codeforgovtech.in/) initiatives.

Protean is developed and maintained by a single maintainer. The contributions
that help most are **bug reports**, **real-world use cases**, and **adapter
packages** built against the public conformance suite.

- Have a question, or a real-world use case to share? [Start a discussion](https://github.com/proteanhq/protean/discussions). Questions are answered there, and the thread stays searchable for the next person who hits the same thing.
- Found a bug? [Open an issue](https://github.com/proteanhq/protean/issues). Clear, reproducible reports are the most valuable contribution you can make, and they are answered as a priority.
- Planning a code or documentation change? Open an issue that describes it. Only collaborators can open pull requests.
- Building an adapter? Adapters live in their own packages, certified against the conformance suite. See the [contributing guide](https://docs.proteanhq.com/community/contributing/setup/).

See [CONTRIBUTING.md](CONTRIBUTING.md) and the
[community](https://docs.proteanhq.com/community/) section for the full picture.

## License

Protean is licensed under the [Apache License 2.0](LICENSE).

**Licensing commitment.** The Protean framework core is, and will remain,
available under the Apache License 2.0. This is a permanent commitment: the
core will not be relicensed to a proprietary or source-available license.

Copyright 2018-2026 Subhash Bhushan C and the Protean contributors.
