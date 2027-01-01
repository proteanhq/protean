"""MySQL and MariaDB behaviour that only a live server can show.

Every test here runs against both servers. One provider serves both servers.
SQLAlchemy reports a different dialect name for each. This adapter therefore
breaks most often in a code branch that works on MySQL and skips MariaDB.

The conformance tests in ``tests/conformance/database/`` check the portable
behaviour. They run against both servers through ``--adapter mysql`` and
``--adapter mariadb``. Each test there skips when the adapter does not declare
the capability it needs. The tests
here cover the behaviour specific to these servers: collation, fractional
seconds, the stored column types and the isolation level.
"""

from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DatabaseError

from protean import Aggregate, Domain, Entity, Index, UnitOfWork, ValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import FieldSpec, field
from tests.shared import MARIADB_URI, MYSQL_URI, provider_adapter

pytestmark = [pytest.mark.mysql, pytest.mark.no_test_domain]

SERVERS = [
    pytest.param(MYSQL_URI, id="mysql"),
    pytest.param(MARIADB_URI, id="mariadb"),
]


class Note(Aggregate):
    title: str | None = field(max_length=50, default=None)
    body: str | None = None
    written_at: datetime | None = None
    tags: list[Any] = field(default_factory=list)
    extra: dict[str, Any] | list[Any] = field(default_factory=dict)
    read_count: int = 0


class Profile(ValueObject):
    # ``Domain.init()`` refuses an index over an annotated ``str`` with no length.
    # A ``text`` spec passes it and reaches the MySQL guard.
    handle = FieldSpec(str, field_kind="text")


class Author(Aggregate, indexes=[Index("profile__handle", name="ix_handle")]):
    profile: Profile | None = None


class Bio(ValueObject):
    text: str | None = field(max_length=900, default=None)


class Writer(Aggregate, indexes=[Index("bio__text", name="ix_bio")]):
    bio: Bio | None = None


class Post(Aggregate):
    title: str | None = field(max_length=50, default=None)
    comments: list["Comment"] = field(default_factory=list)


class Comment(Entity, part_of=Post, indexes=[Index("post_id", name="ix_post")]):
    body: str | None = field(max_length=100, default=None)


@pytest.fixture(params=SERVERS)
def mysql_domain(request):
    domain = Domain(
        name="MySQL behaviour",
        config={
            "identity_type": "uuid",
            "databases": {
                "default": {
                    "provider": "mysql",
                    "database_uri": request.param,
                    "pool_size": 5,
                    "max_overflow": 5,
                }
            },
        },
    )
    domain.register(Note)
    domain.init(traverse=False)

    provider = provider_adapter(domain, "default")
    try:
        with domain.domain_context():
            # Touch the DAO inside the context: column mapping reads
            # ``identity_type`` off the active domain.
            domain.repository_for(Note)._dao
            provider._metadata.create_all(provider._engine)
            yield domain
    finally:
        provider._metadata.drop_all(provider._engine)
        domain.close()


def column_info(domain, column):
    provider = provider_adapter(domain, "default")
    with provider._engine.connect() as conn:
        return conn.execute(
            text(
                "SELECT column_type, character_set_name, collation_name "
                "FROM information_schema.columns "
                "WHERE table_schema = DATABASE() AND table_name = 'note' "
                "AND column_name = :column"
            ),
            {"column": column},
        ).one()


class TestCollation:
    """The default collation of both servers ignores accents and case.

    Without an explicit column collation, a string lookup would match rows that
    differ only in accent or case. The conformance tests expect case-sensitive
    matching, which every other relational provider gives.
    """

    @pytest.fixture(autouse=True)
    def _notes(self, mysql_domain):
        dao = mysql_domain.repository_for(Note)._dao
        for title in ("Alpha", "alpha", "ALPHA"):
            dao.create(title=title)

    @staticmethod
    def titles(mysql_domain, **criteria):
        found = mysql_domain.repository_for(Note)._dao.query.filter(**criteria).all()
        return sorted(note.title for note in found.items)

    def test_exact_is_case_sensitive(self, mysql_domain):
        assert self.titles(mysql_domain, title="Alpha") == ["Alpha"]

    def test_contains_is_case_sensitive(self, mysql_domain):
        assert self.titles(mysql_domain, title__contains="lph") == ["Alpha", "alpha"]

    def test_startswith_is_case_sensitive(self, mysql_domain):
        assert self.titles(mysql_domain, title__startswith="Al") == ["Alpha"]

    def test_endswith_is_case_sensitive(self, mysql_domain):
        assert self.titles(mysql_domain, title__endswith="PHA") == ["ALPHA"]

    def test_iexact_still_matches_every_case(self, mysql_domain):
        assert self.titles(mysql_domain, title__iexact="alpha") == [
            "ALPHA",
            "Alpha",
            "alpha",
        ]

    @pytest.mark.parametrize("column", ["title", "body"])
    def test_every_string_column_inherits_the_table_collation(
        self, mysql_domain, column
    ):
        _, charset, collation = column_info(mysql_domain, column)

        assert charset == "utf8mb4"
        assert collation == provider_adapter(mysql_domain, "default").collation


class TestStoredColumnTypes:
    def test_a_bounded_string_is_a_varchar(self, mysql_domain):
        assert column_info(mysql_domain, "title")[0] == "varchar(50)"

    def test_an_unbounded_string_is_text(self, mysql_domain):
        """MySQL cannot create a VARCHAR with no length."""
        assert column_info(mysql_domain, "body")[0] == "text"

    def test_a_datetime_carries_six_fractional_digits(self, mysql_domain):
        assert column_info(mysql_domain, "written_at")[0] == "datetime(6)"

    def test_an_identifier_is_char_32(self, mysql_domain):
        """The GUID type falls back to CHAR(32) for a UUID identity on these servers."""
        assert column_info(mysql_domain, "id")[0] == "char(32)"


class TestRoundTrips:
    def test_microseconds_survive(self, mysql_domain):
        """A plain DATETIME column drops microseconds on write with no error."""
        written_at = datetime(2026, 9, 21, 13, 45, 6, 123456, tzinfo=UTC)
        dao = mysql_domain.repository_for(Note)._dao
        note = dao.create(title="Timed", written_at=written_at)

        assert dao.get(note.id).written_at == written_at

    def test_four_byte_characters_survive(self, mysql_domain):
        """An emoji needs utf8mb4. On utf8mb3 the server truncates it or raises."""
        dao = mysql_domain.repository_for(Note)._dao
        note = dao.create(title="Deploy 🚀 done")

        assert dao.get(note.id).title == "Deploy 🚀 done"

    def test_a_dict_round_trips_through_json(self, mysql_domain):
        dao = mysql_domain.repository_for(Note)._dao
        note = dao.create(title="Doc", extra={"owner": "ops", "retries": 3})

        assert dao.get(note.id).extra == {"owner": "ops", "retries": 3}

    def test_a_list_round_trips_through_json(self, mysql_domain):
        """MySQL has no array type, so a list is stored as JSON."""
        dao = mysql_domain.repository_for(Note)._dao
        note = dao.create(title="Doc", tags=["urgent", "ops"])

        assert dao.get(note.id).tags == ["urgent", "ops"]


class TestTransactionBehaviour:
    def test_the_session_runs_at_read_committed(self, mysql_domain):
        """InnoDB defaults to REPEATABLE READ.

        At that level a transaction reads the snapshot it opened with. The
        maintainer decided in ADR-0027 that a read sees what other transactions
        have committed.
        """
        provider = provider_adapter(mysql_domain, "default")
        with provider._engine.connect() as conn:
            level = conn.execute(text("SELECT @@transaction_isolation")).scalar()

        assert level.replace("-", " ") == "READ COMMITTED"

    def test_a_rolled_back_unit_of_work_leaves_nothing_behind(self, mysql_domain):
        """InnoDB is transactional, so the whole UoW is one real transaction."""
        dao = mysql_domain.repository_for(Note)._dao
        with UnitOfWork():
            dao.create(title="Kept")

        with pytest.raises(RuntimeError), UnitOfWork():
            dao.create(title="Discarded")
            raise RuntimeError("abandon the unit of work")

        assert [note.title for note in dao.query.all().items] == ["Kept"]

    def test_ddl_commits_the_open_transaction(self, mysql_domain):
        """MySQL has no transactional DDL, so a CREATE or DROP commits what is pending.

        The adapter creates tables on its own connection, outside any Unit of Work.
        Only a caller who runs DDL inside an open transaction meets this constraint.
        The test pins the constraint so that it stays visible.
        """
        provider = provider_adapter(mysql_domain, "default")
        with provider._engine.connect() as conn:
            conn.execute(
                text(
                    "INSERT INTO note (id, title, read_count) "
                    "VALUES ('0123456789abcdef0123456789abcdef', 'Kept', 0)"
                )
            )
            conn.execute(text("CREATE TABLE ddl_probe (id INT)"))
            conn.rollback()
            conn.execute(text("DROP TABLE ddl_probe"))

        with provider._engine.connect() as conn:
            surviving = conn.execute(text("SELECT COUNT(*) FROM note")).scalar()

        assert surviving == 1


class TestIndexKeyWidthGuard:
    """The guard replaces MySQL's error 1071 with a message that names the field.

    The tests run the guard against a live server, including the value-object
    shadow column, a case that once reached ``create_all()`` unguarded.
    """

    @staticmethod
    def build(uri, aggregate_cls, value_object_cls):
        domain = Domain(
            name="MySQL key widths",
            config={
                "identity_type": "uuid",
                "databases": {"default": {"provider": "mysql", "database_uri": uri}},
            },
        )
        try:
            domain.register(value_object_cls)
            domain.register(aggregate_cls)
            domain.init(traverse=False)

            provider = provider_adapter(domain, "default")
            try:
                with domain.domain_context():
                    domain.repository_for(aggregate_cls)._dao
                    provider._metadata.create_all(provider._engine)
            finally:
                provider._metadata.drop_all(provider._engine)
        finally:
            domain.close()

    @pytest.mark.parametrize("uri", SERVERS)
    def test_an_unbounded_value_object_column_is_named(self, uri):
        with pytest.raises(IncorrectUsageError) as exc:
            self.build(uri, Author, Profile)

        assert "profile__handle" in str(exc.value)
        assert "TEXT" in str(exc.value)

    @pytest.mark.parametrize("uri", SERVERS)
    def test_an_oversized_value_object_column_is_named(self, uri):
        with pytest.raises(IncorrectUsageError) as exc:
            self.build(uri, Writer, Bio)

        assert "bio__text" in str(exc.value)
        assert "3600 bytes" in str(exc.value)

    @pytest.mark.parametrize("uri", SERVERS)
    def test_what_the_servers_do_without_the_guard(self, uri):
        """The two servers disagree, and neither outcome is fit to ship.

        MySQL raises 1071, echoes the table's SQL and names neither the aggregate
        nor the declaration. MariaDB raises nothing. It shortens the key to a
        768-character prefix with no error. It records 1071 as a note. The index
        then covers only part of the column.
        """
        domain = Domain(
            name="MySQL raw key",
            config={
                "identity_type": "uuid",
                "databases": {"default": {"provider": "mysql", "database_uri": uri}},
            },
        )
        domain.init(traverse=False)
        provider = provider_adapter(domain, "default")
        create = (
            "CREATE TABLE wide_probe ("
            "  bio_text VARCHAR(900) CHARACTER SET utf8mb4,"
            "  INDEX ix_bio (bio_text)"
            ")"
        )
        try:
            with provider._engine.connect() as conn:
                try:
                    conn.execute(text(create))
                except DatabaseError as exc:
                    assert "max key length is 3072 bytes" in str(exc)
                    return

                definition = conn.execute(text("SHOW CREATE TABLE wide_probe")).one()[1]
                assert "`bio_text`(768)" in definition
        finally:
            with provider._engine.connect() as conn:
                conn.execute(text("DROP TABLE IF EXISTS wide_probe"))
                conn.commit()
            domain.close()


class TestAssociationColumnWidth:
    """MySQL maps an association column with no length to TEXT.

    For a string identity, a foreign key on that TEXT column cannot be indexed
    and does not match the VARCHAR(36) identity it points at.
    """

    @pytest.mark.parametrize("uri", SERVERS)
    def test_the_foreign_key_matches_the_identity_it_points_at(self, uri):
        domain = Domain(
            name="MySQL associations",
            config={
                "identity_type": "string",
                "databases": {"default": {"provider": "mysql", "database_uri": uri}},
            },
        )
        try:
            domain.register(Post)
            domain.register(Comment)
            domain.init(traverse=False)
            provider = provider_adapter(domain, "default")
            try:
                with domain.domain_context():
                    domain.repository_for(Comment)._dao
                    provider._metadata.create_all(provider._engine)

                    with provider._engine.connect() as conn:
                        columns = dict(
                            conn.execute(
                                text(
                                    "SELECT column_name, column_type "
                                    "FROM information_schema.columns "
                                    "WHERE table_schema = DATABASE() "
                                    "AND table_name = 'comment'"
                                )
                            ).all()
                        )
                        indexed = (
                            conn.execute(
                                text(
                                    "SELECT column_name FROM information_schema.statistics "
                                    "WHERE table_schema = DATABASE() "
                                    "AND table_name = 'comment' AND index_name = 'ix_post'"
                                )
                            )
                            .scalars()
                            .all()
                        )

                assert columns["post_id"] == columns["id"] == "varchar(36)"
                assert indexed == ["post_id"]
            finally:
                provider._metadata.drop_all(provider._engine)
        finally:
            domain.close()


class TestStorageEngineAndRowFormat:
    """The provider gives its guarantees only on InnoDB with DYNAMIC rows.

    The server operator sets the engine and the row format. Protean names both in
    each table it creates.
    """

    @pytest.mark.parametrize("uri", SERVERS)
    def test_created_tables_are_innodb_with_dynamic_rows(self, uri):
        domain = Domain(
            name="MySQL storage",
            config={
                "identity_type": "uuid",
                "databases": {"default": {"provider": "mysql", "database_uri": uri}},
            },
        )
        domain.register(Note)
        domain.init(traverse=False)

        provider = provider_adapter(domain, "default")
        try:
            with domain.domain_context():
                domain.repository_for(Note)._dao
                provider._metadata.create_all(provider._engine)

                with provider._engine.connect() as conn:
                    engine, row_format = conn.execute(
                        text(
                            "SELECT engine, row_format "
                            "FROM information_schema.tables "
                            "WHERE table_schema = DATABASE() "
                            "AND table_name = 'note'"
                        )
                    ).one()

            assert engine == "InnoDB"
            assert row_format == "Dynamic"
        finally:
            provider._metadata.drop_all(provider._engine)
            domain.close()

    @pytest.mark.parametrize("uri", SERVERS)
    def test_a_compact_table_caps_the_key_at_767_bytes(self, uri):
        """The width guard checks against 3072 bytes, which is the DYNAMIC limit.

        Under COMPACT the server refuses a key the guard would pass, so Protean
        names the row format.
        """
        domain = Domain(
            name="MySQL row format",
            config={
                "identity_type": "uuid",
                "databases": {"default": {"provider": "mysql", "database_uri": uri}},
            },
        )
        domain.init(traverse=False)
        provider = provider_adapter(domain, "default")
        try:
            with provider._engine.connect() as conn:
                with pytest.raises(DatabaseError) as exc:
                    conn.execute(
                        text(
                            "CREATE TABLE compact_probe ("
                            "  s VARCHAR(300) CHARACTER SET utf8mb4,"
                            "  INDEX ix (s)"
                            ") ENGINE=InnoDB ROW_FORMAT=COMPACT"
                        )
                    )

            # The key takes 1200 bytes. That passes the guard's 3072-byte limit and
            # exceeds the 767 bytes of a COMPACT row. MySQL and MariaDB word the
            # error differently.
            assert "767 bytes" in str(exc.value)
        finally:
            with provider._engine.connect() as conn:
                conn.execute(text("DROP TABLE IF EXISTS compact_probe"))
                conn.commit()
            domain.close()


class TestCompositeKeyBoundary:
    """InnoDB applies the 3072-byte cap to the whole key.

    A fixed-width column next to a near-limit string pushes the key over the cap.
    These tests pin the guard's boundary to the server's, on both sides.
    """

    @staticmethod
    def build(uri, max_length):
        domain = Domain(
            name=f"MySQL boundary {max_length}",
            config={
                "identity_type": "uuid",
                "databases": {"default": {"provider": "mysql", "database_uri": uri}},
            },
        )

        try:

            class Edge(
                Aggregate,
                indexes=[Index("slug", "rank", name="ix_edge")],
                domain=domain,
            ):
                slug: str | None = field(max_length=max_length, default=None)
                rank: int | None = None

            domain.init(traverse=False)

            provider = provider_adapter(domain, "default")
            try:
                with domain.domain_context():
                    domain.repository_for(Edge)._dao
                    provider._metadata.create_all(provider._engine)
            finally:
                provider._metadata.drop_all(provider._engine)
        finally:
            domain.close()

    @pytest.mark.parametrize("uri", SERVERS)
    def test_the_key_that_exactly_fills_the_budget_is_created(self, uri):
        """767 characters take 3068 bytes, and the Integer adds 4, for exactly 3072.

        The guard counts the Integer and must still accept this key.
        """
        self.build(uri, 767)

    @pytest.mark.parametrize("uri", SERVERS)
    def test_one_character_more_is_refused_by_the_guard(self, uri):
        """The key takes 3076 bytes.

        A guard that skips the Integer counts 3072 bytes. It then lets this key
        reach ``create_all()``, and the server answers with error 1071.
        """
        with pytest.raises(IncorrectUsageError) as exc:
            self.build(uri, 768)

        assert "3076 bytes" in str(exc.value)

    @pytest.mark.parametrize("uri", SERVERS)
    def test_the_server_refuses_exactly_what_the_guard_refuses(self, uri):
        """The guard's boundary is right only when it matches the server's.

        The test sends the same pair of keys as raw DDL, with no Protean code
        involved.
        """
        domain = Domain(
            name="MySQL raw boundary",
            config={
                "identity_type": "uuid",
                "databases": {"default": {"provider": "mysql", "database_uri": uri}},
            },
        )
        domain.init(traverse=False)
        provider = provider_adapter(domain, "default")

        def create(length):
            with provider._engine.connect() as conn:
                conn.execute(text("DROP TABLE IF EXISTS boundary_probe"))
                conn.execute(
                    text(
                        f"CREATE TABLE boundary_probe ("
                        f"  s VARCHAR({length}) CHARACTER SET utf8mb4, n INT,"
                        f"  INDEX ix (s, n)"
                        f") ENGINE=InnoDB ROW_FORMAT=DYNAMIC"
                    )
                )
                conn.commit()

        try:
            create(767)
            with pytest.raises(DatabaseError) as exc:
                create(768)
            assert "3072 bytes" in str(exc.value)
        finally:
            with provider._engine.connect() as conn:
                conn.execute(text("DROP TABLE IF EXISTS boundary_probe"))
                conn.commit()
            domain.close()


class TestDefaultCollationPerServer:
    """MySQL and MariaDB spell the accent- and case-sensitive utf8mb4 collation differently.

    Neither name works on the other server. One constant for both failed at
    CREATE TABLE with `Unknown collation` on every MariaDB before 11.4.5, which
    includes 10.11 LTS.
    """

    @pytest.mark.parametrize("uri", SERVERS)
    def test_the_default_is_the_one_the_server_has(self, uri):
        domain = Domain(
            name="MySQL collation default",
            config={
                "identity_type": "uuid",
                "databases": {"default": {"provider": "mysql", "database_uri": uri}},
            },
        )
        domain.register(Note)
        domain.init(traverse=False)

        provider = provider_adapter(domain, "default")
        try:
            with domain.domain_context():
                domain.repository_for(Note)._dao
                provider._metadata.create_all(provider._engine)

                with provider._engine.connect() as conn:
                    is_mariadb = (
                        "mariadb"
                        in str(conn.execute(text("SELECT VERSION()")).scalar()).lower()
                    )
                    table_collation = conn.execute(
                        text(
                            "SELECT table_collation FROM information_schema.tables "
                            "WHERE table_schema = DATABASE() AND table_name = 'note'"
                        )
                    ).scalar()

            expected = "utf8mb4_uca1400_as_cs" if is_mariadb else "utf8mb4_0900_as_cs"
            assert provider.collation == expected
            assert table_collation == expected
        finally:
            provider._metadata.drop_all(provider._engine)
            domain.close()

    @pytest.mark.parametrize("uri", SERVERS)
    def test_each_server_only_offers_the_name_chosen_for_it(self, uri):
        """The default collation follows the dialect, because each server offers its own name.

        MySQL has never had a `uca1400` collation, so the MariaDB name is not an
        option there in any version. MariaDB gained the `utf8mb4_0900_*` aliases
        in 11.4.5, so a recent MariaDB accepts both names. MariaDB 10.11 LTS and
        11.4.4 refuse the MySQL name with `Unknown collation`. These results come
        from a CREATE TABLE on 10.6, 10.11, 11.4.4 and 11.4.13.
        """
        domain = Domain(
            name="MySQL collation probe",
            config={
                "identity_type": "uuid",
                "databases": {"default": {"provider": "mysql", "database_uri": uri}},
            },
        )
        domain.init(traverse=False)
        provider = provider_adapter(domain, "default")
        try:
            with provider._engine.connect() as conn:
                is_mariadb = (
                    "mariadb"
                    in str(conn.execute(text("SELECT VERSION()")).scalar()).lower()
                )
                offered = set(
                    conn.execute(
                        text(
                            "SELECT collation_name FROM information_schema.collations "
                            "WHERE collation_name IN "
                            "('utf8mb4_0900_as_cs', 'utf8mb4_uca1400_as_cs')"
                        )
                    ).scalars()
                )

            if is_mariadb:
                # Whether MariaDB offers the MySQL name depends on its version.
                assert provider.collation == "utf8mb4_uca1400_as_cs"
            else:
                assert offered == {"utf8mb4_0900_as_cs"}
                assert provider.collation == "utf8mb4_0900_as_cs"
        finally:
            domain.close()
