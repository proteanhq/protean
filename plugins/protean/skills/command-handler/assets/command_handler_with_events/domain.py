"""Publish and archive an article through a command handler, raising domain events.

Usage:
    command = PublishArticle(
        article_id="ART-001",
        published_at=datetime.now(UTC),
    )
    domain.process(command, asynchronous=False)
"""

from datetime import UTC, datetime
from enum import Enum

from protean import Aggregate, Command, CommandHandler, Domain, Event, handle
from protean.fields import auto, field

domain = Domain()


class ArticleStatus(Enum):
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    ARCHIVED = "ARCHIVED"


class ArticlePublished(Event, part_of="Article"):
    """An article was published."""

    article_id: str
    title: str = field(max_length=200)
    published_at: datetime


class ArticleArchived(Event, part_of="Article"):
    """An article was archived."""

    article_id: str
    archived_at: datetime
    reason: str | None = field(max_length=200, default=None)


class Article(Aggregate):
    """A piece of writing for publication."""

    article_id: str = auto(identifier=True)
    title: str = field(max_length=200)
    body: str | None = None
    status: ArticleStatus = ArticleStatus.DRAFT
    published_at: datetime | None = None
    archived_at: datetime | None = None

    def publish(self, published_at: datetime):
        if self.status != ArticleStatus.DRAFT:
            raise ValueError(f"Cannot publish article in '{self.status.value}' status")

        self.status = ArticleStatus.PUBLISHED
        self.published_at = published_at

        self.raise_(
            ArticlePublished(
                article_id=self.article_id,
                title=self.title,
                published_at=published_at,
            )
        )

    def archive(self, reason: str = None):
        if self.status != ArticleStatus.PUBLISHED:
            raise ValueError(f"Cannot archive article in '{self.status.value}' status")

        archived_at = datetime.now(UTC)
        self.status = ArticleStatus.ARCHIVED
        self.archived_at = archived_at

        self.raise_(
            ArticleArchived(
                article_id=self.article_id,
                archived_at=archived_at,
                reason=reason,
            )
        )


class PublishArticle(Command, part_of="Article"):
    """A request to publish a draft article."""

    article_id: str
    published_at: datetime | None = None


class ArchiveArticle(Command, part_of="Article"):
    """A request to archive a published article."""

    article_id: str
    reason: str | None = field(max_length=200, default=None)


class ArticleCommandHandler(CommandHandler, part_of=Article):
    """Handles the commands that change an Article."""

    @handle(PublishArticle)
    def handle_publish(self, command: PublishArticle):
        article = domain.repository_for(Article).get(command.article_id)
        published_at = command.published_at or datetime.now(UTC)
        article.publish(published_at=published_at)
        domain.repository_for(Article).add(article)

    @handle(ArchiveArticle)
    def handle_archive(self, command: ArchiveArticle):
        article = domain.repository_for(Article).get(command.article_id)
        article.archive(reason=command.reason)
        domain.repository_for(Article).add(article)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        # Save the article directly to keep the example short. An application
        # creates it through a command.
        article = Article(
            article_id="ART-001",
            title="Introduction to DDD",
            body="Domain-Driven Design is an approach...",
        )
        domain.repository_for(Article).add(article)
        print(f"Created article: {article.article_id} (status: {article.status.value})")

        publish_cmd = PublishArticle(
            article_id="ART-001",
            published_at=datetime.now(UTC),
        )
        domain.process(publish_cmd, asynchronous=False)
        print("Article published")

        published_article = domain.repository_for(Article).get("ART-001")
        print(f"Article status: {published_article.status.value}")
