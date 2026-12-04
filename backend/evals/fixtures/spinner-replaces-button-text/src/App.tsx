import { ExportButton } from "./ExportButton";

export function App() {
  return (
    <main>
      <h1>Exports</h1>
      <ExportButton onRequest={async () => undefined} />
    </main>
  );
}
