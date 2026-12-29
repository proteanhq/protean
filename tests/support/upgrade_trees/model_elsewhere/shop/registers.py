# isort: skip_file
from protean import Index
from shop.customers import Customer, SupplierSqliteModel
from shop.domain import shop

shop.register(
    Customer,
    schema_name="crm_customers",
    indexes=[Index.from_sql("sqlite", "CREATE INDEX a ON crm_customers (email)")],
)
shop.register(SupplierSqliteModel, schema_name="crm_suppliers")
