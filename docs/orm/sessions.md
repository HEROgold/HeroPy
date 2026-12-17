# Which session a model call uses

You can call `sale.add()` or `Sale.get(1)` without passing a session. This page says which session the call then uses, and whether you have to commit.

Bind an engine once, when the app starts. Every example below assumes this, and a `Sale` model with a unique `name` and an optional `note`.

```python
from sqlmodel import Field, Session, create_engine

from herogold.orm import BaseModel, bind, orm_session


class Sale(BaseModel, table=True):
    name: str = Field(unique=True)
    note: str | None = None


engine = create_engine("postgresql+psycopg:///app")
bind(engine)
```

A call that needs a new session when no engine is bound raises `NoEngineBoundError`.

## The order

A call uses the first of these that exists:

| | Session | Who commits |
|---|---|---|
| 1 | The session you pass to the call | You |
| 2 | The session the row is in | You, or the scope that opened it |
| 3 | The open [scope](scopes.md): the `with` block of `orm_session()` or `Scoped.begin()`, or a `@transactional` function | The scope, when its outermost block ends |
| 4 | A new session for this one call | The call itself, before it returns |

In cases 1 to 3 the call only flushes. The database checks the change and assigns ids, but nothing is saved until the commit.

This order applies to `add`, `update`, `delete`, `get`, `get_all`, `from_` and `count`, to reading `row.custom_data` or an original-form relationship (`Relationship(Target)`), and to assigning or deleting one. `get`, `get_all`, `from_` and `count` are called on the class, so case 2 does not apply to them. Typed relationships (`Relationship[Target]()`) use this order for reads only. To change one, the row must be in a session. See [Relationships](relationships.md).

### 1. The session you pass

```python
with Session(engine) as session:
    Sale(name="apple").add(session)
    session.commit()
```

### 2. The session the row is in

A row you loaded through a session stays in that session until the session closes. Its writes go there too.

```python
with Session(engine) as session:
    sale = Sale.get(1, session)
    sale.note = "ripe"
    sale.update()
    session.commit()  # without this line the note is lost
```

As with any SQLModel session, the commit also saves the change without `update()`. Calling `update()` sends it to the database now.

The row's own session comes before an open scope. If you call `sale.update()` inside `with orm_session():`, the scope does not save it. `session.commit()` does.

### 3. The open scope

```python
with orm_session():
    Sale(name="apple").add()
    Sale(name="pear").add()
# both are saved here, or neither
```

A scope counts only in the thread and asyncio task that opened it. A call in another thread gets its own session, so it does not see what the scope has not committed yet.

### 4. A new session for this call

```python
Sale(name="apple").add()
```

The call opens a session, commits and closes it. If the write fails, the call rolls back and later calls are not affected. If you gave `bind()` a [`scope_span`](scopes.md#scope_span), it wraps each of these calls, because each one is a transaction of its own.

## When a write fails inside a scope

A failed write fails the whole scope. Catching the error does not rescue it: the scope raises `PendingRollbackError` when it ends, or at the next call that needs the database, and nothing is saved.

```python
from sqlalchemy.exc import IntegrityError

with orm_session():  # raises PendingRollbackError, and saves nothing
    for name in ("apple", "apple", "pear"):
        try:
            Sale(name=name).add()
        except IntegrityError:
            pass
```

To skip bad rows and keep the rest, give each risky write its own nested scope. Only that nested scope is undone.

```python
with orm_session():  # saves apple and pear
    for name in ("apple", "apple", "pear"):
        try:
            with orm_session():
                Sale(name=name).add()
        except IntegrityError:
            pass
```

A session you pass works the same way. After a failed write, call `session.rollback()` before you use it again.

A nested scope costs two extra statements, `SAVEPOINT` and `RELEASE`, so the ORM does not open one for every write.

## Rows after their session has closed

In case 4 the session is closed by the time you get the row. The same is true for a row from a scope once the scope has ended. The row is then detached, which means it is in no session.

- Its values stay readable.
- Reading `custom_data` or a relationship runs a query. The first read loads it for every row that came from the same query, so a loop over `Sale.get_all()` costs one extra query and not one per row. Relationships declared as `Relationship(Target)` without `batched=True` still run one query per row.
- Changing a value saves nothing until you call `update()`, also when you change it inside a new scope.

```python
sale = Sale.get(1)
sale.note = None
sale.update()
```

`update()` on a row that came from the database saves the fields you changed, including those you set to `None`. Fields you did not change keep whatever the database holds now, even if someone else changed them after you loaded the row.

`update()` on a row you made yourself works differently. `Sale(id=1, name="plum").update()` saves the fields that are not `None` and leaves the others alone, so it cannot clear a field.

Rows from your own `Session` follow SQLModel's rules. A commit expires their values, so they can't be read once that session has closed, unless you create it with `expire_on_commit=False`.

## Results

`Sale.from_(Sale.name, "apple")` loads every matching row before it returns, so you can call `.first()`, `.one()` or `.all()` on the result after the session has closed. `Sale.count()` asks the database each time.

## Moving from the shared session

Earlier versions had one session, `Model.session`, that every call without a session shared. It is gone, because a commit by one caller also saved the unfinished work of another, and one failed write broke the calls after it.

| Before | Now |
|---|---|
| `_BaseModel.session = my_session` | `bind(engine)`. Assigning `session` has no effect. |
| `Sale.session.exec(query)` | `with orm_session() as session: session.exec(query)` |
| `SessionMixin`, `constants.session`, `constants.engine` | `orm_session()` and your own engine |
| The engine that `db_config.ini` describes, used on its own | `bind(create_engine(DATABASE_URL))`, with `DATABASE_URL` from `herogold.orm.core.constants` |
| Changing a loaded row and letting a later call commit it | `row.update()`, or load and change the row inside one scope |
