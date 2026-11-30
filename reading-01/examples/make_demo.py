"""Build a small, self-authored, two-column PDF from text. Python 3 only."""
import argparse
from pathlib import Path


def make_pdf(path):
    lines = []

    def line(x, y, text, size=10, font="Regular"):
        lines.append(f"BT /{font} {size} Tf {x} {y} Td ({text}) Tj ET")

    line(60, 734, "Reading Order Across a Two-Column Research Page", 18, "Bold")
    for label, x in [("Upper left", 60), ("Upper right", 324)]:
        for row in range(1, 7):
            line(x, 680 - row * 16, f"{label} observation number {row}.")
    line(62, 515, "Combined Results from the Two Experimental Groups", 16, "Bold")
    for label, x in [("Lower left", 60), ("Lower right", 324)]:
        for row in range(1, 7):
            line(x, 475 - row * 16, f"{label} observation number {row}.")

    stream = "\n".join(lines).encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /Regular 4 0 R /Bold 5 0 R >> >> /Contents 6 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>",
        f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream",
    ]
    data = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(f"{index} 0 obj\n".encode() + obj + b"\nendobj\n")
    startxref = len(data)
    data.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        data.extend(f"{offset:010d} 00000 n \n".encode())
    data.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
                f"startxref\n{startxref}\n%%EOF\n".encode())
    path.write_bytes(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    make_pdf(parser.parse_args().output)
