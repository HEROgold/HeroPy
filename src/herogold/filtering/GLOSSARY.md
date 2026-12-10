# herogold.filtering

Turns a line of text such as `status:open -owner:ana` into a test that says whether an item matches.

## Language

**Query**:
The text a user types to narrow a list. It is made of **Conditions** and **Search text**, joined by spaces, `OR`, `-` and parentheses.
_Avoid_: search string, filter string, expression

**Attribute**:
A property of the items being filtered that a **Query** can name, together with the comparisons its type allows.
_Avoid_: field, column, qualifier, key

**Condition**:
One use of an **Attribute** in a **Query**, such as `status:open` or `created:>2024-01-01`.
_Avoid_: clause, term, predicate

**Search text**:
The bare words in a **Query** that name no **Attribute**. An item matches when the **Attributes** set aside for searching contain the words.
_Avoid_: free text, keywords

**Multi-valued attribute**:
An **Attribute** whose value is a collection, such as the labels of a ticket. A **Condition** on it holds when any element matches, and the negated **Condition** holds when none do.
_Avoid_: list filter, array field, tags
