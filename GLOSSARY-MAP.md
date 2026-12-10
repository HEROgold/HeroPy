# Glossary Map

## Contexts

- [ORM](./GLOSSARY.md): models that act as repositories over a database the app chooses
- [Filtering](./src/herogold/filtering/GLOSSARY.md): turns a text query into a test for items

## Relationships

- **Filtering → ORM**: Filtering knows nothing about the ORM. The ORM adapts a **Query** to its own models, so a **Query** can narrow a database table as well as a list in memory.
