type Row = { id: number; label: string };

export function RowList({
  rows,
  onRemove,
}: {
  rows: Row[];
  onRemove: (id: number) => void;
}) {
  return (
    <ul className="rows">
      {rows.map((row) => (
        <li key={row.id}>
          <span>{row.label}</span>
          <button
            className="rows__delete"
            onMouseDown={() => onRemove(row.id)}
            aria-label={`Delete ${row.label}`}
          >
            Delete
          </button>
        </li>
      ))}
    </ul>
  );
}
