import { useState } from "react";

export function Products() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--products">
      <h2>Products</h2>
      <input
        aria-label="Search products"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/products/new">Add products</a>
    </section>
  );
}
