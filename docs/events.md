# Events

`herogold.events` lets a class declare typed events, subscribe to other events and publish them. Run [examples/events.py](../examples/events.py) to see it work.

## Terms

- **Event**: something a class announces, declared as an attribute, such as `placed = Event[OrderPlaced]()`.
- **Event data**: the frozen dataclass an event carries. It subclasses `EventData`.
- **Consumer**: a function or method that takes the event data and returns `None`. It can be `async def`.
- **Bus**: the object all events go through. `default_bus` is the one every event uses unless you pass another.

## Choose what to listen to

| You want | Write |
| --- | --- |
| One kind of event from any object | `@subscribe(OrderPlaced)` above the method |
| Every event | `@subscribe(EventData)` above the method |
| One event of one object | `shop.placed.subscribe(mailer.send)` |
| A function, a lambda or a class you can't edit | `default_bus.subscribe(OrderPlaced, print)` |

An object's event always reaches the bus too. A consumer that is subscribed in several places is called once per event.

## When a subscription starts and ends

| Subscribed with | Starts | Ends |
| --- | --- | --- |
| `@subscribe(...)` | When an object of the class is created, just before its `__init__` runs | When nothing else refers to the object, or at `bus.unregister(mailer)` |
| `.subscribe(...)` | At the call | At `unsubscribe`. Until then the bus or event keeps the consumer in memory |

Keep a reference to an object that uses `@subscribe`. A bare `Mailer()` that nothing stores hears no events.

Declaring `placed = Event[OrderPlaced]()` subscribes nothing. The publisher only looks up the consumers when it calls `publish`.

## Sync and async consumers

Write a consumer with `def` or `async def`. You subscribe and publish in the same way:

```python
class Mailer:
    @subscribe(OrderPlaced)
    async def send(self, data: OrderPlaced) -> None:
        await smtp.send(...)
```

| | `def` | `async def` |
| --- | --- | --- |
| Runs | before `publish` returns, one after another | as an asyncio task, after `publish` returns, at the same time as others |
| While it waits | the publisher and the event loop wait too | the rest of the app keeps running |
| Handles events in the order they were published | yes | with `limit=1` |
| Needs a running event loop | no | yes, in this thread or [another one](#async-consumers-and-threads). Otherwise it fails with a `RuntimeError` |

All sync consumers of an event are done before its async ones start. An async consumer sees the context variables the publisher had.

Await the result of `publish` to wait for the async consumers of that one event:

```python
shop.placed.publish(OrderPlaced(1))                  # doesn't wait
outcome = await shop.placed.publish(OrderPlaced(1))  # waits for every consumer
```

If the waiting publisher is cancelled, the consumers keep running.

### Limit an async consumer

An async consumer can still be busy with one event when the next one starts. A burst of 1000 events starts it 1000 times at once, and it can finish them in another order. If a message is edited twice and saving the first edit takes longer, the old text overwrites the new one.

Set a `limit` to change that:

```python
class Mirror:
    @subscribe(MessageEdited, limit=1)      # one at a time, in the order they were published
    async def save(self, data: MessageEdited) -> None: ...

    @subscribe(OrderPlaced, limit=5)        # at most five calls at once
    async def call_webhook(self, data: OrderPlaced) -> None: ...

default_bus.subscribe(OrderPlaced, post, limit=5)
shop.placed.subscribe(post, limit=5)
```

- Events over the limit wait for their turn. None are dropped, so a consumer that never catches up uses more and more memory.
- Each subscription has its own limit, and with `@subscribe` so does each object. To keep two kinds of events in order, subscribe once to a base class they share.
- If a consumer is subscribed to an object's event and to the bus, the limit on the object's event counts.
- A limit does nothing for a sync consumer.
- A limited consumer must not await an event that it hears itself. It would keep its turn while it waits for that same turn. Publish without `await` there.

### Shut down

`asyncio.run` cancels tasks that are still running when the app ends. Call `join` first to let consumers finish:

```python
cancelled = await default_bus.join(timeout=10)
```

It also waits for consumers that start meanwhile or that wait for their turn. After the timeout it cancels the ones that are left, waits until they stop, and returns them. A consumer that catches `asyncio.CancelledError` and carries on delays `join` until it is done.

`join` covers every consumer on the bus, whoever subscribed it. Call it from the application, not from a library. A library that needs its own shutdown should use [its own bus](#use-a-separate-bus). A consumer can't call `join` on its own bus, because it would wait for itself.

## When a consumer fails

A consumer should handle its own errors where it can. When one does raise, the other consumers still run, and the failure shows up in two places.

**The publisher gets it back.** `publish` returns a `PublishFailed`, which is an `ExceptionGroup`, with the failures so far. Those are the sync ones. Await it to get the async ones too. Without failures you get a `Published`. The group is returned, not raised, so check for it:

```python
outcome = await shop.placed.publish(OrderPlaced(1))
if isinstance(outcome, PublishFailed):
    print("follow-ups that failed:", outcome.exceptions)
```

**The bus publishes `ConsumerFailed`.** Subscribe to it to hear every failure on the bus in one place:

```python
@subscribe(ConsumerFailed)
def log(self, failed: ConsumerFailed) -> None:
    logger.error("%s failed on %s", failed.consumer, failed.event, exc_info=failed.error)
```

When nobody subscribed to `ConsumerFailed`, the bus reports the failure itself, even if the publisher got it back:

- With a running event loop, it calls the [loop's exception handler](https://docs.python.org/3/library/asyncio-eventloop.html#error-handling-api), which prints the traceback unless you replace it.
- Without one, it logs an error to the `herogold.events` logger.

A consumer of `EventData` hears `ConsumerFailed` too, but that doesn't count as handling it. If a consumer of `ConsumerFailed` fails, the bus reports both errors and publishes nothing more.

A consumer that `join` cancels hasn't failed, so there is no `ConsumerFailed`. A publisher that waits for it gets a `ConsumerCancelled` in the group.

If a consumer publishes an event itself, it gets that event's group. To pass the failures on, raise the group in the consumer. It then arrives as a group inside the outer group.
### Why consumers don't return results

`publish` could return what each consumer returned. It doesn't, because the publisher would then depend on who is listening. Consumers return `None`, and `Published` is a list with one `None` per consumer. To send an answer back, publish another event.

## The Event protocol

`herogold.protocols.Event[**P, Return]` describes any event with `subscribe`, `unsubscribe` and `publish`, whatever its consumers take and return. Write functions against it to accept other event implementations too. The event of an object, such as `shop.placed`, fits `Event[[OrderPlaced], None]`.

## Threads

Sync consumers run one after another, in the thread that calls `publish`. A slow one delays the ones after it, and the publisher.

This module takes no locks, so follow two rules when more than one thread publishes:

- Make each consumer thread-safe. Two threads that publish at the same time can run the same consumer at the same time.
- Subscribe before you start the threads.

For example, a counter that several threads can publish to needs its own lock:

```python
class OrderCounter:
    def __init__(self) -> None:
        self.count = 0
        self._lock = Lock()

    @subscribe(OrderPlaced)
    def add(self, data: OrderPlaced) -> None:
        with self._lock:
            self.count += 1
```

### Async consumers and threads

A thread without an event loop can publish to async consumers. They run on the event loop that the bus remembers:

```python
async def main() -> None:
    mailer = Mailer()                                    # the bus remembers this loop
    await asyncio.to_thread(work)

def work() -> None:
    outcome = shop.placed.publish(OrderPlaced(1))        # sync failures, doesn't wait
    everything = outcome.wait(timeout=10)                # all failures, blocks this thread
```

- You don't have to pass the loop. The bus remembers it when you subscribe, publish or call `join` while the loop runs. Creating an object that uses `@subscribe` counts too.
- If you only subscribe before the loop starts, and only threads publish, the bus never sees the loop. Async consumers then fail with a `RuntimeError`. Subscribe one of them inside `main` to prevent that.
- The bus keeps the first loop until it stops. A thread that runs its own loop uses that one for the events it publishes.
- Sync consumers still run in the publishing thread, so they must be thread-safe.
- `wait` raises a `TimeoutError` when the time is up, and the consumers keep running. In a thread with a running event loop it raises a `RuntimeError`, because it would block the loop. Use `await` there.

To run the sync consumers on the loop too, hand over the whole call. The thread then doesn't get the outcome:

```python
loop.call_soon_threadsafe(shop.placed.publish, OrderPlaced(1))
```

## Use a separate bus

Pass a bus to keep events away from `default_bus`, for example in tests, where subscriptions on `default_bus` carry over from one test to the next:

```python
bus = EventBus()

class Shop:
    placed = Event[OrderPlaced](bus)

class Mailer:
    @subscribe(OrderPlaced, bus)
    def send(self, data: OrderPlaced) -> None: ...
```

## Limits

- A class with `__slots__` that declares an `Event` needs `"__dict__"` in them, because each object stores its consumers there.
- A class with `__slots__` that uses `@subscribe` needs `"__weakref__"` in them. For a dataclass, write `@dataclass(slots=True, weakref_slot=True)`.
- `@subscribe` goes above any other decorator on the method.
- `inspect.signature` shows `(*args, **kwargs)` for a class that uses `@subscribe`. See [below](#signatures-and-fastapi).
- `copy.deepcopy` gives the copy the same bus and no consumers of its own. `copy.copy` shares the consumers with the original. Either copy is subscribed by `@subscribe` like any new object.

## Signatures and FastAPI

`@subscribe` wraps the `__new__` of its class, and `inspect.signature` reads that wrapper before `__init__`. Type checkers still see the real constructor, so this only matters to code that reads signatures at runtime. FastAPI does: with `Depends(Mailer)` it asks for query parameters named `args` and `kwargs`, and answers 422. A subclass that defines its own `__init__` isn't affected.

Pass a function instead of the class. This also keeps one `Mailer` alive, where `Depends(Mailer)` would create one per request that stops hearing events once the request is done with it:

```python
mailer = Mailer()

def get_mailer() -> Mailer:
    return mailer

@app.get("/")
def index(mailer: Annotated[Mailer, Depends(get_mailer)]) -> None: ...
```

A possible fix inside `herogold.events` is to also set `__signature__` on the class, which `inspect.signature` reads first. It has to be a descriptor that builds the signature when it is read, because `@dataclass` writes `__init__` after `@subscribe` has run. It returns the signature of the `__init__` or `__new__` that the wrapper hides, without its first parameter, and raises `AttributeError` when read on an instance. A prototype made `Depends(Mailer)` work for plain classes, dataclasses and slotted dataclasses on Python 3.12 and 3.14.
