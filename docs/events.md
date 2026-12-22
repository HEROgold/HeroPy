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

The other consumers still run. Then `publish` raises one `ExceptionGroup` with every failure:

```python
try:
    shop.placed.publish(OrderPlaced(1))
except* ConnectionError as group:
    ...
```

If a consumer publishes an event itself, failures of that second event arrive as a group inside the group. `except*` finds them there.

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
- `inspect.signature` shows `(*args, **kwargs)` for a class that uses `@subscribe`.
- `copy.deepcopy` gives the copy the same bus and no consumers of its own. `copy.copy` shares the consumers with the original. Either copy is subscribed by `@subscribe` like any new object.
