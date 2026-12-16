import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
// index.css first: it declares the cascade layer order before the theme's CSS does.
import './index.css'
import { Theme } from '@astryxdesign/core/theme'
import { themes, defaultThemeSlug } from './astryx-themes'
import { useColorMode } from './useColorMode'
import App from './App'
import { installNetworkTracking } from './net'

installNetworkTracking()

function Root() {
  const { mode, toggle } = useColorMode()
  return (
    <Theme theme={themes[defaultThemeSlug]} mode={mode}>
      <App mode={mode} onToggleMode={toggle} />
    </Theme>
  )
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Root />
  </StrictMode>,
)
