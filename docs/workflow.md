# The monument workflow

California Business and Professions Code section 8771 requires that monuments be
located and referenced by a licensed land surveyor or civil engineer before a street
is improved or resurfaced, reset afterwards, and that corner records be filed with the
county surveyor. Cornerwatch follows every monument in a work zone through that cycle.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> Identified: inside a work zone
    Identified --> Requested: request emailed to the engineer
    Requested --> Referenced: ties recorded or pre-construction record
    Referenced --> Reset: post-construction visit
    Reset --> Filed: post-construction corner record
    Referenced --> Filed: post-construction corner record
    Identified --> Excluded: outside the limits of work (with reason)
    Requested --> Excluded
    Filed --> [*]
    Excluded --> [*]
```

1. **Import** the monument layer and the year's paving list. Each project is matched to
   the monuments in its work zone; they start as *Identified*.
2. **Send a perpetuation request** to the project engineer. The email lists every
   monument with coordinates and a CSV, links to the field packet and asks the engineer
   to acknowledge. Monuments become *Requested*. Reminders go out automatically as the
   start date approaches.
3. **Reference** each monument before construction. In the field packet the surveyor
   records ties (reference mark, bearing, distance) and photos. With at least
   `CORNERWATCH_MIN_TIES` ties (default 2) the monument is *Referenced*. Uploading the
   pre-construction corner record has the same effect. A monument that is not found
   raises an alert on the timeline.
4. **Reset** after construction: a post-construction visit (reset, witness set or found
   undisturbed) marks it *Reset*.
5. **File** the post-construction corner record. Upload it on the project page and tick
   the monuments it covers; they become *Record filed*.
6. **Close** the project. Cornerwatch refuses until every monument is filed or excluded
   with a reason.

## Countdown colours

| Colour | Meaning |
| --- | --- |
| Red | Construction has started and monuments are not referenced |
| Orange | Starts within `CORNERWATCH_CRITICAL_DAYS` (14) and not referenced |
| Amber | Starts within `CORNERWATCH_WARNING_DAYS` (45) and not referenced |
| Blue | Scheduled further out |
| Teal | Everything referenced; waiting for construction |
| Purple | Under construction; waiting for resets and records |
| Green | Every record filed; ready to close |

## Working offline

Open a project's field packet and tap **Save for offline** while you have a signal.
The packet, its photos and the app shell are stored on the device. Observations saved
without a connection are kept on the device and uploaded when it reconnects; each one
carries an ID so a retried upload is never stored twice. The banner at the top shows
anything still waiting.
