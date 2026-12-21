import './globals.css';
import 'maplibre-gl/dist/maplibre-gl.css';
export const metadata = { title: 'Sentinel · Seismic intelligence', description: 'Observación sísmica de Panamá' };
export default function Layout({children}: {children: React.ReactNode}) { return <html lang="es"><body>{children}</body></html>; }
