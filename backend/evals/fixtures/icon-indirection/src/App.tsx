import { Toolbar } from "./Toolbar";

export function App() {
  return (
    <main>
      <h1>Orders</h1>
      <Toolbar onDelete={() => undefined} onPrint={() => undefined} />
    </main>
  );
}
