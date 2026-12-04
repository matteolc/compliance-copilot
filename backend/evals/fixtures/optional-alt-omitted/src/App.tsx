import { ProductImage } from "./ProductImage";

const FEATURED = { id: 7, src: "/p/lamp.jpg", name: "Brass desk lamp" };
const HERO = { id: 0, src: "/hero/autumn.jpg" };

export function App() {
  return (
    <main>
      <h1>Catalogue</h1>
      <ProductImage src={HERO.src} />
      <ProductImage src={FEATURED.src} alt={FEATURED.name} />
    </main>
  );
}
