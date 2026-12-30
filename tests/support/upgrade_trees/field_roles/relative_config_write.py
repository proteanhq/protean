def configure() -> None:
    from .domain_plain import domain

    domain.config["identity_type"] = "string"
