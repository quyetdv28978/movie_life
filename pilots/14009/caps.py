s = open("base.ass").read()
out = open("sub.ass", "w")
print(
    s[: s.index("Dialogue:")]
    .replace("120,120,520", "80,80,218")
    .replace("Sans,54", "Sans,61"),
    file=out,
)


def stamp(t):
    return "0:00:%05.2f" % t


for l in s.splitlines():
    if not l.startswith("Dialogue:"):
        continue
    v = l.split(",", 9)
    a, b = [float(x.split(":")[-1]) for x in v[1:3]]
    words = v[-1].replace("\\N", " ").split()
    while words:
        n = min(len(words), 3 if len(words) != 4 else 2)
        end = a + (b - a) * n / len(words)
        line = " ".join(words[:n])
        assert len(line) <= 28
        print(
            "Dialogue: 0," + stamp(a) + "," + stamp(end) + ",Default,,0,0,0,," + line,
            file=out,
        )
        words = words[n:]
        a = end
