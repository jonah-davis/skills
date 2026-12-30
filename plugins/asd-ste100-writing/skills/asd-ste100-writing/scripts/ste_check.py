"""Review a draft against local word lists. Adapted from Hermes Agent, MIT."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
import re


WORD = re.compile(r"[A-Za-z0-9]+(?:[-'][A-Za-z0-9]+)*")
ENTRY = re.compile(r"([^=>(]+?)(?:\s+\(([^)]+)\))?\s+(=|->)\s+(.+)")


def entries(directory, kind, separator):
    path = directory / f"dictionary-{kind}.md"
    result = defaultdict(list)
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        match = ENTRY.fullmatch(line.strip())
        if match and match[3] == separator:
            result[match[1].strip().lower()].append(line.strip())
    if not result:
        raise ValueError(f"No recognizable {kind} entries in {path}")
    return result


def check(draft, approved, unapproved, terms):
    phrases = defaultdict(list)
    for phrase in set(approved) | set(terms):
        words = tuple(phrase.lower().split())
        if words:
            phrases[words[0]].append(words)
    for choices in phrases.values():
        choices.sort(key=len, reverse=True)
    unknown = Counter()
    ambiguous = set()
    used = set()
    long_sentences = []
    for paragraph in re.split(r"\n\s*\n", draft):
        for sentence in re.split(r"(?<=[.!?])\s+", paragraph):
            tokens = WORD.findall(sentence.lower())
            if len(tokens) > 15:
                long_sentences.append((len(tokens), " ".join(sentence.split())))
            i = 0
            while i < len(tokens):
                word = tokens[i]
                for phrase in phrases.get(word, ()):
                    if tuple(tokens[i:i + len(phrase)]) == phrase:
                        head = " ".join(phrase)
                        if head in terms:
                            used.add(head)
                        if head in approved and head in unapproved:
                            ambiguous.add(head)
                        i += len(phrase)
                        break
                else:
                    if not word.isdigit():
                        unknown[word] += 1
                    i += 1
    print("Unmatched vocabulary")
    for word, count in sorted(unknown.items()):
        print(f"  {word} x{count}", *unapproved.get(word, []))
    print("Declared terms used")
    for head in sorted(used):
        print(" ", head)
    print("Check part of speech and meaning")
    for head in sorted(ambiguous):
        print(" ", *approved[head], *unapproved[head], sep="\n  ")
    print("Sentence estimates over 15 words")
    for count, sentence in long_sentences:
        print(f"  {count} words: {sentence}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("lookup").add_argument("words", nargs="+")
    review = modes.add_parser("check")
    review.add_argument("draft", type=Path)
    review.add_argument("--tn", action="append", default=[])
    args = parser.parse_args()
    try:
        approved = entries(args.directory, "approved", "=")
        unapproved = entries(args.directory, "unapproved", "->")
        if args.mode == "lookup":
            for term in args.words:
                key = term.lower()
                print(term, *(approved.get(key, []) + unapproved.get(key, [])
                              or ["No matching entry"]), sep="\n  ")
        else:
            terms = {" ".join(term.lower().split()) for term in args.tn}
            check(args.draft.read_text(encoding="utf-8-sig"), approved, unapproved, terms)
    except (OSError, UnicodeError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()
