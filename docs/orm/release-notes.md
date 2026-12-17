# ORM release notes

This release adds typed relationships, batched loading, repositories and transaction scopes to `herogold.orm`. The version number is set when the release PR merges.

## New

- Typed relationships: `Relationship[Optional["Team"]]()` and `Relationship[list["Player"]]()`. `configure()` pairs them and generates the foreign-key columns and link tables. See [Relationships](relationships.md).
- Batched loading. The first read of a relationship loads it for every row the same query returned, with one `IN` query per 500 rows. `count_statements`, `assert_statements` and `forbid_unbatched_loads` in `herogold.orm` test this.
- Related lists. `team.players.append(player)` writes through the owner's session and never commits.
- `Repository` and `QuerySet`, with soft-delete aware queries, bulk `update`, `soft_delete` and `purge`, and `upsert`. See [Repository and QuerySet](repository.md).
- Scopes: `orm_session()`, `Scoped.begin()`, `bind()`, `on_commit()` and the `@transactional` decorator. Nested scopes join the outer transaction in a SAVEPOINT. See [Scopes](scopes.md).
- ADRs [0002](../adr/0002-pinning-a-column-on-a-plain-column-needs-a-migration-note.md) and [0003](../adr/0003-a-nested-begin-joins-the-outer-scope.md).
- `custom_data` reads in batches and its writes no longer commit. See [custom_data](relationships.md#custom_data).

## Migration note

Pinning `column=` on a column that already exists as a plain column attaches a foreign key to it. Alembic autogenerate proposes a new constraint for it. Before you apply that revision, check that no existing row holds a value with no matching row in the target table, because the constraint cannot be created while such rows exist. State in the revision that you checked. A relationship without `column=` never does this: it raises and asks you to choose.

`custom_data` needs no migration: the `<table>_custom_data` link tables keep their names and columns. A write to `row.custom_data` used to commit at once. It now stays in the caller's transaction, so commit it yourself.

`add`, `update` and `delete` no longer commit a session you pass them. They flush it, so commit it yourself. Without a session they use the row's session, then the open scope, and only then open and commit one of their own. The shared `Model.session` and `SessionMixin` are gone: call `bind(engine)` instead. [Which session a model call uses](sessions.md) has the rules and a table of what to change. See [ADR 0001](../adr/0001-orm-commits-only-owned-sessions.md).

The old form, `Relationship(Target)`, now behaves like `custom_data`. Assigning it on a row in your session no longer commits, one query loads it for every row of a result, `= None` removes the link, and a soft-deleted target reads as `None` where it used to be returned. The `batched` argument is gone, because every relationship is batched. See [custom_data](relationships.md#custom_data).

The byte budget of `custom_data` now applies to every write, and not only to the API layer. Code that stored more than 10 KB gets an `OutOfSpaceError`: raise `custom_data_size_limit` on the model. Changes inside `custom_data.data`, such as `data["tags"].append("ripe")`, used to be lost and are now saved.

`APIModel` runs each create, update and delete as one transaction. A request that fails halfway saves nothing. `CustomDataContainer` is gone: assign `item.custom_data` instead.

Run `configure()` before `create_all` and before Alembic reads the metadata. Add it to `env.py`.

## Unchanged

The old form, `Relationship(Target)`, keeps its association table. Existing models and tables need no change. Type checkers type it as `Target | None`, while the new form types instances as the declared type.
