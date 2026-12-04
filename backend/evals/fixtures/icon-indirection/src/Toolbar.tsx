import { IconButton } from "./IconButton";

export function Toolbar({
  onDelete,
  onPrint,
}: {
  onDelete: () => void;
  onPrint: () => void;
}) {
  return (
    <div className="toolbar">
      <IconButton icon="trash" onClick={onDelete} />
      <IconButton icon="printer" onClick={onPrint} />
    </div>
  );
}
