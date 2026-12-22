# Events

`herogold.events` lets a class declare typed events, subscribe to other events and publish them. Run [examples/events.py](../examples/events.py) to see it work.

## Terms

- **Event**: something a class announces, declared as an attribute, such as `placed = Event[OrderPlaced]()`.
- **Event data**: the frozen dataclass an event carries. It subclasses `EventData`.
- **Consumer**: a function or method that takes the event data and returns `None`.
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

## When a consumer fails

Publishing is meant to be fire and forget: the publisher announces something and doesn't depend on what the consumers do with it. So a consumer should handle its own errors where it can.

When a consumer does raise, the other consumers still run. Then `publish` returns one `ExceptionGroup` with every failure. It doesn't raise the group, so check for it:

```python
outcome = shop.placed.publish(OrderPlaced(1))
if isinstance(outcome, ExceptionGroup):
    logger.error("order 1 had failures", exc_info=outcome)
```

The return type is `Iterable[None] | ExceptionGroup[Exception]`. A type checker reports code that uses the result without handling the group. `ty` and pyrefly don't report a call that ignores the result, and nothing happens at runtime either, so a bare `shop.placed.publish(...)` hides failures.

If a consumer publishes an event itself, it gets that event's group. To pass the failures on, raise the group in the consumer. It then arrives as a group inside the outer group.

### Why consumers don't return results

`publish` could return what each consumer returned. It doesn't, because the publisher would then depend on who is listening. Consumers return `None`, and without failures `publish` returns one `None` per consumer. To send an answer back, publish another event.

## The Event protocol

`herogold.protocols.Event[**P, Return]` describes any event with `subscribe`, `unsubscribe` and `publish`, whatever its consumers take and return. Write functions against it to accept other event implementations too. The event of an object, such as `shop.placed`, fits `Event[[OrderPlaced], None]`.
## Threads

Consumers run one after another, in the thread that calls `publish`. A slow consumer delays the ones after it, and the publisher.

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

## Async

`publish` is sync, and type checkers reject an `async def` consumer. You can call `publish` from async code, but the event loop waits until every consumer is done.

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
