from protean import Domain

domain = Domain(name="VerifyDemo")
# Port 1 refuses connections, so no Message DB service is needed.
domain.config["event_store"] = {
    "provider": "message_db",
    "database_uri": "postgresql://message_store@127.0.0.1:1/message_store",
}
