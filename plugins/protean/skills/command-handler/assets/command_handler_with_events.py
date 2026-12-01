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

from protean import Domain, handle
from protean.fields import DateTime, Identifier, String, Text

domain = Domain()


class ArticleStatus(Enum):
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    ARCHIVED = "ARCHIVED"


@domain.event(part_of="Article")
class ArticlePublished:
    """An article was published."""

    article_id: Identifier(required=True)
    title: String(required=True)
    published_at: DateTime(required=True)


@domain.event(part_of="Article")
class ArticleArchived:
    """An article was archived."""

    article_id: Identifier(required=True)
    archived_at: DateTime(required=True)
    reason: String()


@domain.aggregate
class Article:
    """An article that moves from draft to published to archived."""

    article_id: Identifier(identifier=True)
    title: String(required=True)
    body: Text()
    status: String(choices=ArticleStatus, default=ArticleStatus.DRAFT.value)
    published_at: DateTime()
    archived_at: DateTime()

    def publish(self, published_at: datetime):
        if self.status != ArticleStatus.DRAFT.value:
            raise ValueError(f"Cannot publish article in '{self.status}' status")

        self.status = ArticleStatus.PUBLISHED.value
        self.published_at = published_at

        self.raise_(
            ArticlePublished(
                article_id=self.article_id,
                title=self.title,
                published_at=published_at,
            )
        )

    def archive(self, reason: str = None):
        if self.status != ArticleStatus.PUBLISHED.value:
            raise ValueError(f"Cannot archive article in '{self.status}' status")

        archived_at = datetime.now(UTC)
        self.status = ArticleStatus.ARCHIVED.value
        self.archived_at = archived_at

        self.raise_(
            ArticleArchived(
                article_id=self.article_id,
                archived_at=archived_at,
                reason=reason,
            )
        )


@domain.command(part_of="Article")
class PublishArticle:
    """A request to publish a draft article."""

    article_id: Identifier(required=True)
    published_at: DateTime()


@domain.command(part_of="Article")
class ArchiveArticle:
    """A request to archive a published article."""

    article_id: Identifier(required=True)
    reason: String()


@domain.command_handler(part_of=Article)
class ArticleCommandHandler:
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


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        # Save the article directly to keep the example short. An application
        # creates it through a command.
        article = Article(
            article_id="ART-001",
            title="Introduction to DDD",
            body="Domain-Driven Design is an approach...",
        )
        domain.repository_for(Article).add(article)
        print(f"Created article: {article.article_id} (status: {article.status})")

        publish_cmd = PublishArticle(
            article_id="ART-001",
            published_at=datetime.now(UTC),
        )
        domain.process(publish_cmd, asynchronous=False)
        print("Article published")

        published_article = domain.repository_for(Article).get("ART-001")
        print(f"Article status: {published_article.status}")
