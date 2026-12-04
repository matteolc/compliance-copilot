import { useState } from "react";

export function Orders() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--orders">
      <h2>Orders</h2>
      <input
        aria-label="Search orders"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/orders/new">Add orders</a>
    </section>
  );
}
