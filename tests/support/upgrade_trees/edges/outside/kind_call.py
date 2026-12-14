from pkgdomain import domain


class Report:
    pass


class ReportModel:
    pass


domain.aggregate(Report)
domain.register_database_model(ReportModel, part_of=Report)
