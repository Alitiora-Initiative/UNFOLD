type Metric = { kind: "metric"; label: string; value: number };

export function assembleCountDocument(title: string, rows: number, columns: number): { title: string; blocks: Metric[] } {
  if (title.length < 1 || title.length > 80) throw new Error("title length");
  if (!Number.isInteger(rows) || rows < 0) throw new Error("rows");
  if (!Number.isInteger(columns) || columns < 0) throw new Error("columns");
  return {
    title,
    blocks: [
      { kind: "metric", label: "Rows", value: rows },
      { kind: "metric", label: "Columns", value: columns },
    ],
  };
}

const title = process.argv[2] ?? "";
const rows = Number(process.argv[3]);
const columns = Number(process.argv[4]);
const document = assembleCountDocument(title, rows, columns);
process.stdout.write(`${document.blocks.length} ${document.blocks[0]?.value} ${document.blocks[1]?.value}\n`);
