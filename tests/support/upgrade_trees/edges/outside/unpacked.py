from pkgdomain import domain

ARGS = ()
OPTIONS = {"stream_category": "reports"}


class Report:
    pass


class Summary:
    pass


domain.register(Report, *ARGS)
domain.register(Summary, **OPTIONS)
