import '@fontsource/barlow-semi-condensed/latin-500.css';
import '@fontsource/barlow-semi-condensed/latin-600.css';
import { createRoot } from 'react-dom/client';
import './design/tokens.css';
import './app.css';
import { App } from './App.tsx';
import { Safe } from './panels/Safe.tsx';

createRoot(document.getElementById('root')!).render(
  <Safe>
    <App />
  </Safe>,
);
