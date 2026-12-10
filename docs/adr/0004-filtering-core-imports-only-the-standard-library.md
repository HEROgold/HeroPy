# The filtering core imports only the standard library

`herogold.filtering` turns a query into a Python function and imports nothing outside the standard library, like the rest of the herogold core (`dependencies = []`). Anything that needs SQLAlchemy or SQLModel, such as turning a query into a database query, lives in `herogold.orm` behind its extra.

## Considered options

- A compiler inside `herogold.filtering` that emits a raw SQL string with `?` placeholders. Rejected: it cannot be used with a SQLModel select without `text()`, and the ORM already maps operators onto columns for `RequestFilter`, so it would add a second operator table.
- A `filtering` extra that installs SQLAlchemy, with the adapter in `herogold.filtering`. Rejected: the adapter needs the ORM's models and operator table, so it belongs next to them.
