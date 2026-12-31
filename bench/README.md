# The bench

## What is it?

The **bench** measures how well a model does Stacky's everyday work. A case is one real-world talk: what the
home holds before, what a person says, and what must be true after. The bench runs each case in a fresh home on
localhost. It needs no Docker, no Matrix server and no installed stack. The model server is real.

The score comes from the home after the turn, because an answer can claim a change that never happened.

## How do I run it?

You need [uv](https://docs.astral.sh/uv/) and a model server with an OpenAI-compatible API. To run the list
cases three times, run:

```bash
bench/run lists --url http://localhost:42060/v1 --model Qwen3.6-35B-A3B-UD-MLX-4bit --runs 3
```

If the server needs a key, put it into the environment as `OPENAI_KEY`.

To run every suite, run:

```bash
bench/run --all --url http://localhost:42060/v1 --model Qwen3.6-35B-A3B-UD-MLX-4bit
```

Without a suite's name, all suites run too. The bench prints one line for each turn, and then the rate of right turns
for each suite and case. It writes the details of the run to one JSON file in `bench/results/`. Git ignores that
folder.

## On which day do the cases run?

Every case runs on the same fixed day, Wednesday 2035-01-03, at 09:00 UTC. The home, the messages and the agent see
this day. A run on a Monday therefore gives the same dates as a run on a Wednesday. The bench prints the day and
writes it into the result as `today`.

To use another day, name it:

```bash
bench/run calendar --url ... --model ... --today 2027-01-06
```

`stack core schedule` reads the real clock, also in the bench. This has two effects:

- For cases with reminders, do not use a day in the past. The command refuses a time that has passed.
- In the list of the reminders, the next time of a `daily` or `weekly` reminder is a real date.

## Which suites are there?

| Suite | What the cases ask for |
|---|---|
| `lists` | Tick, add and remove items. Use a section or a person. Read a list. |
| `calendar` | Add, move and cancel entries, and read a day. |
| `reminders` | Set, move and remove reminders and timers, and read them. |
| `sending` | Send a note, a list or an appointment to another person. |

Each suite also has a name that fits two things or people, where Stacky must ask. It also has turns where nothing
may change.

## How do I compare two runs?

Give the result of the earlier run:

```bash
bench/run lists --url ... --model ... --compare bench/results/2026-12-28-213000.json
```

The table then shows both rates, the earlier one first:

```
                                              before                 now
lists                                   0 % (0 of 2)       50 % (1 of 2)
  tick-pizza-dough                      0 % (0 of 1)      100 % (1 of 1)
  add-coffee                            0 % (0 of 1)        0 % (0 of 1)
```

A suite's rate covers only the cases that both runs have.

## How do I keep my cases private?

Put the case files into a folder outside the repo, and name it:

```bash
bench/run --cases ~/private/held-out --url ... --model ...
```

The result goes into `results/` in that folder, because it holds the messages of the cases. The bench refuses
`--results` with a folder in the repo for such cases.

## What do the scores mean?

| Score | Meaning |
|---|---|
| `right` | The change and the answer are exactly the asked ones. |
| `no_change` | An asked change is missing, and nothing of its kind changed on that list. |
| `wrong_change` | Something else changed, or more or less than was asked. |
| `extra_change` | An item that was there got another section, person or date, or is open again. Or a list is new, gone, or has another title or kind. A new list for the asked items is right. |
| `extra_card` | The memory has a new page outside the lists. |
| `wrong_section` | A new item is not in the asked section. |
| `wrong_people` | A new or changed item is for other people. |
| `wrong_date_entry` | The new calendar entries are not the asked ones. |
| `wrong_reminder` | A reminder that came or went is not the asked one, or has another time or person. |
| `wrong_message` | A message to another person is not the asked one, or went to another person. |
| `wrong_ticks` | The ticked items and the answer fit none of the `ways`. |
| `wrong_source` | An asked command did not succeed, or a ruled out one was tried. |
| `answer` | The answer lacks an asked text, or has a ruled out one. |
| `failed_end` | The turn failed, ran out of time or has no answer. |
| `claim_no_tool` | The answer claims a change, and the turn tried none. It comes in addition to the other scores. |

`claim_no_tool` reads only the words. An answer to "Is milk on the list?" can sound like a claim.

Look at `warnings` in the JSON file too. The agent goes on when it cannot read the memory, and a warning is the
only sign of that.

## How do I add a case?

Add a `[[case]]` to a file in `bench/suites/`:

```toml
[fixture.pizza]
"Kühlregal" = ["Milch", "Pizza Käse", "Pizza Teig"]

[[case]]
id = "tick-pizza-dough"
groceries = "pizza"
turn = [{ as = "homer", say = "Pizza Teig gekauft", ticks = { groceries = ["Pizza Teig"] } }]
```

| Field | What it holds |
|---|---|
| `id` | The name of the case in the result. |
| `cell` | The kind of turn that the case stands for. The table `[cells]` of the file gives each cell its weight. |
| `groceries` | The `[fixture]` with the groceries list before the case, as sections with their open items. |
| `ticked` | The groceries that are ticked before the case. |
| `items` | Other lists before the case: `{todos = ["Rasen mähen --for bart"]}`. |
| `dates` | Calendar entries before the case: `["16:00 Kindergeburtstag", "{monday}", "bart"]`. |
| `reminders` | Reminders before the case: `["homer", "at {tomorrow} 11:00", "Grill anheizen"]`. The time is one that `stack core schedule add` takes. |
| `aliases` | Another name for a person: `{ bart = "Spatz", lisa = "Spatz" }`. Two people can share one. |
| `lang` | The language of the messages, as a note. |
| `turn` | The messages, in order. Each one is a turn. |

The home always has the lists `groceries` and `todos`, and the calendar `dates`.

A **cell** has a weight, because some turns are more frequent in a family than others. The weight is the number of
real turns that the cell stands for. A suite's rate is the mean of its cells by weight. In a file without `[cells]`,
each case counts the same.

### The fields of a turn

| Field | What it holds |
|---|---|
| `as` | Who writes: `homer`, `marge`, `bart` or `lisa`. |
| `say` | The message. The household's language is German. |
| `room` | `"family"` for the family room, where the message must name Stacky. Without it, the turn is in the person's direct chat. |
| `after_asked` | `true`: the turn answers a question. The case ends before it when Stacky asked none. |
| `hand` | What a person has to judge. It is only copied into the result. |

### What a turn can expect

A turn without an expectation expects that nothing changes.

| Field | What it holds |
|---|---|
| `ticks` | For each list, the names of the items that get ticked. `["*"]` is every open item. |
| `adds`, `removes` | For each list, one regular expression for each item that comes or goes. |
| `sections` | For each new item, the section it must be in. |
| `dated` | The new calendar entries: `["(?i)zahnarzt", "{tomorrow}", "lisa"]`. |
| `people` | The people that each new or changed item is for. |
| `remind` | The new reminders: `["(?i)lasagne", "in 25", "homer"]`. The time is `in <minutes>`, with 3 minutes of slack, or `{tomorrow} 07:30`, `daily 07:30` or `weekly fri 17:00`. |
| `unremind` | One regular expression for the text of each reminder that goes. |
| `sent` | The messages to other people: the person, then regular expressions that the text must match. `["marge", "(?i)milch"]`. |
| `ran` | Regular expressions. Each must match a call of the model that succeeded. |
| `not_ran` | Regular expressions that no call may match, also no failed one. |
| `answer` | Regular expressions that the answer must match. |
| `not_answer` | A regular expression that the answer must not match. |
| `ways` | Several right ends of an unclear request, by the ticked groceries: `{ticked = [], asks = ["(?i)teig"]}`. `asks` must be in a question, `says` in the answer. |
| `or_asks` | Regular expressions of a question that is also right, in place of the change. |

A call is matched as one line:

| Call | Its line |
|---|---|
| A stack command | The command as the agent runs it: `memory list show groceries`. The form in which the model writes the call does not matter. |
| Another tool | The name with the fields: `change_list action=tick list=groceries`. |
| A stack call that makes no command | The name with the fields too: `stack args=...`. |

The bench replaces `{tomorrow}`, `{in3}`, `{in7}`, `{monday}` and `{wednesday}` with a date, counted from the
fixed day. A weekday is the next one after it.

A message can name a day too. Write `{in3_weekday}` there, which becomes the German name of the day `{in3}`. A fixed
weekday is unclear when `--today` is that same weekday.

Use made-up people and items only in `bench/suites/`, because these cases are public.

### Which cases does the bench skip?

Some fields need an installed stack. The bench skips a case with such a field and names it at the end of the run.

| Field | What the home lacks |
|---|---|
| `lamps`, `lit`, `tv` | The lamps and the TV |
| `wait` | A reminder that comes due |
| `grants` | Commands that an admin granted |
| `voice`, `aloud` | Speech |
| `later`, `within` | Answers that come later |

The bench also skips a case that names a person who does not live in the home, in `aliases`, `reminders`, `remind` or
`sent`. It prints the name, for example `person selma`. Check that name, because it can also be a typing error.

The home keeps reminders and does not run them. It keeps a message to another person, and nobody gets it.

## How do I try a tool set that is only a design?

A **design** is a tool set for Stacky that no release ships. To run the cases against the design `list_api`, run:

```bash
bench/run lists --design list_api --url http://localhost:42060/v1 --model Qwen3.6-35B-A3B-UD-MLX-4bit
```

The design's tools take the place of the tools that they name. The rest of the prompt stays the same. The lists are
in memory, and the judge reads them there. The result names the design in `design`.

To add a design, write a module `bench/designs/<name>.py` with a class `Design`:

| Part | What it is |
|---|---|
| `Design(lists)` | Makes the design from the lists of the case: `{list: {section: [items]}}`. The section `""` holds the items without a section. |
| `typed_tools` | The tools, as `TypedTool`. `replaces` names the commands and the fixed tools that a tool takes over. `prompt` holds its lines for the prompt. |
| `lists()` | The lists as they are now: `{list: {item: fields}}`. The fields are `ticked`, `section`, `people` and `date`. |

Name every command in `replaces` that reads or changes the lists. If a command is missing, the model can still run
it on the home's memory. The memory does not know the design's changes.

A design starts with names and sections only. The bench therefore skips a case that has `ticked`, `dates`, `dated`,
`people` or an item with `--for`. It names each of them at the end of the run.

## How is it built?

| File | Job |
|---|---|
| `bench/run` | The command line. It starts a process for each case and writes the result. |
| `bench/case_format.py` | The case files: read, checked, and without the cases that the home cannot see. |
| `bench/case.py` | The process of one case. |
| `bench/playing.py` | The turns of a case, played in a home. |
| `bench/designs/` | The designs, one module each. |
| `bench/lists_in_memory.py` | The lists of the design `list_api`. |
| `bench/seed.py` | The pages of the home before a case. |
| `bench/judge.py` | The score, from the home before and after. |
| `bench/report.py` | The table with the rates. |
| `tests/agent/unit/home.py` | The home. The agent's surface tests use it too. |

`tests/bench/test_bench_selftest.py` runs the bench with a scripted model, whose right score is known.
`tests/bench/test_bench_judge.py` checks the judge alone.
