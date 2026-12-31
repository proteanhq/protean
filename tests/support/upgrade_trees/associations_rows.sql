BEGIN TRANSACTION;
CREATE TABLE author (
	id VARCHAR(36) NOT NULL,
	name VARCHAR(50),
	_version INTEGER,
	PRIMARY KEY (id),
	UNIQUE (id)
);
INSERT INTO "author" VALUES('a-1','Ann',0);
CREATE TABLE blog_post (
	drafted_by VARCHAR(255),
	id VARCHAR(36) NOT NULL,
	title VARCHAR(100),
	author_uuid VARCHAR(255),
	PRIMARY KEY (id),
	UNIQUE (id)
);
INSERT INTO "blog_post" VALUES(NULL,'18266618-988c-4739-ac8f-7efc66936677','Out','a-1');
INSERT INTO "blog_post" VALUES('a-1','8ac79aa0-449d-4b6e-8acf-1460e992d393','Waiting',NULL);
CREATE TABLE book (
	isbn VARCHAR(13) NOT NULL,
	title VARCHAR(100),
	_version INTEGER,
	PRIMARY KEY (isbn),
	UNIQUE (isbn)
);
INSERT INTO "book" VALUES('111','Book 111',0);
INSERT INTO "book" VALUES('222','Book 222',0);
CREATE TABLE comment (
	id VARCHAR(36) NOT NULL,
	text VARCHAR(200),
	book_isbn VARCHAR,
	PRIMARY KEY (id),
	UNIQUE (id)
);
INSERT INTO "comment" VALUES('47961669-91dc-4304-a6ef-0562d1172ad1','Good','111');
INSERT INTO "comment" VALUES('3196f4cf-d597-4b79-8df4-c974ac052497','Long','111');
INSERT INTO "comment" VALUES('6da71256-4aee-45cb-a6c9-336b6cac7ce0','Short','222');
CREATE TABLE customer (
	customer_code VARCHAR(10) NOT NULL,
	name VARCHAR(50),
	_version INTEGER,
	PRIMARY KEY (customer_code),
	UNIQUE (customer_code)
);
CREATE TABLE note (
	id VARCHAR(36) NOT NULL,
	text VARCHAR(200),
	order_id VARCHAR,
	PRIMARY KEY (id),
	UNIQUE (id)
);
CREATE TABLE "order" (
	id VARCHAR(36) NOT NULL,
	addresses JSON,
	others JSON,
	by_kind JSON,
	address_street VARCHAR(100),
	billing_street VARCHAR(100),
	gift_to_street VARCHAR(100),
	buyer_customer_code VARCHAR,
	payer_ref VARCHAR,
	_version INTEGER,
	PRIMARY KEY (id),
	UNIQUE (id)
);
INSERT INTO "order" VALUES('o-1','[]','[]','{}',NULL,'Main',NULL,NULL,'c-1',0);
CREATE TABLE order_item (
	id VARCHAR(36) NOT NULL,
	sku VARCHAR(20),
	order_id VARCHAR,
	PRIMARY KEY (id),
	UNIQUE (id)
);
INSERT INTO "order_item" VALUES('186c5226-ec21-49e6-9cf5-4ddf217c4504','pen','o-1');
INSERT INTO "order_item" VALUES('3dd5c1bb-d2cc-47f9-8747-7c7765b62950','ink','o-1');
CREATE TABLE parcel (
	id VARCHAR(36) NOT NULL,
	weight VARCHAR(10),
	shipment_id VARCHAR,
	PRIMARY KEY (id),
	UNIQUE (id)
);
INSERT INTO "parcel" VALUES('75bd84a3-b2ce-4cf2-8d5b-64b11a8773a0','2kg','f9852730-913f-454d-a422-98837330f1f5');
CREATE TABLE return (
	id VARCHAR(36) NOT NULL,
	returned_on DATE,
	order_id VARCHAR,
	PRIMARY KEY (id),
	UNIQUE (id)
);
CREATE TABLE review (
	id VARCHAR(36) NOT NULL,
	verdict VARCHAR(20),
	isbn VARCHAR,
	PRIMARY KEY (id),
	UNIQUE (id)
);
INSERT INTO "review" VALUES('f4cccc1d-d4c2-45c5-bdef-04943db55400','Review of 111','111');
INSERT INTO "review" VALUES('8c9953fc-98ca-4757-85b4-d6a2f59994a3','Review of 222','222');
CREATE TABLE shipment (
	id VARCHAR(36) NOT NULL,
	order_id VARCHAR,
	PRIMARY KEY (id),
	UNIQUE (id)
);
INSERT INTO "shipment" VALUES('f9852730-913f-454d-a422-98837330f1f5','o-1');
COMMIT;
