"""LEN control passages (DESIGN-v2 §4.3 item 7).

Four short, neutral passages, written once and frozen with the stimuli. Each passage must:
  - contain no digits, number words or mathematical vocabulary (checked by ae.validate), and
  - add as many tokens as the IRREL y/z block does, within the tolerance in config.json.
    Measured with the o200k_base proxy tokenizer; the pilot re-checks this with the API's input_tokens.
"""

PASSAGES = [
    "The park near the old station is quiet in the early morning. A gardener rakes leaves along the gravel "
    "path while sparrows hop between the benches. Mist hangs over the pond and slowly lifts as the sun rises "
    "above the hedges. Later, families arrive with bicycles and picnic blankets, and the cafe by the gate "
    "opens its shutters for the day.",

    "The reading room of the town library has tall windows and long oak tables. Visitors speak in low "
    "voices, and the steady sound is the turning of pages. A librarian sorts returned books onto a wooden "
    "cart and wheels it between the shelves. In winter the radiators tick softly, and the room smells "
    "faintly of old paper, ink and wax polish.",

    "A narrow footpath follows the cliffs above the bay. Gulls circle over the water, and the wind carries "
    "the smell of salt and wild thyme. Walkers stop at a weathered bench to watch fishing boats return to "
    "the harbour. In the evening the lighthouse beam sweeps slowly across the waves and the rocky shore, "
    "and the path grows still.",

    "Before dawn, the bakery on the corner is already warm and bright. The baker shapes loaves on a floured "
    "counter while the ovens hum in the back room. Through the window, delivery vans pass along the empty "
    "street. By the time the early customers arrive, the shelves are full of bread, rolls and pastries, and "
    "the kettle is on.",
]

# Words that would make a passage look computational or instruction-like. Checked case-insensitively.
BANNED_WORDS = [
    "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "first", "second", "third",
    "once", "twice", "number", "numbers", "sequence", "sequences", "mod", "modulo", "compute", "calculate",
    "value", "values", "step", "steps", "find", "solve", "answer", "problem", "equation", "variable", "sum",
    "product", "integer", "count", "ignore", "irrelevant", "relevant", "note",
]
