import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
// index.css first: it declares the cascade layer order before the theme's CSS does.
import './index.css'
import { Theme } from '@astryxdesign/core/theme'
import { themes, defaultThemeSlug } from './astryx-themes'
import App from './App'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Theme theme={themes[defaultThemeSlug]} mode="dark">
      <App />
    </Theme>
  </StrictMode>,
)
