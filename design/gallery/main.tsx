import '@fontsource/barlow-semi-condensed/latin-500.css'
import '@fontsource/barlow-semi-condensed/latin-600.css'
import '../../web/src/design/tokens.css'
import '../../web/src/design/design.css'
import './gallery.css'
import { createRoot } from 'react-dom/client'
import { Flow } from './Flow'
import { Marks } from './Marks'

const view = new URLSearchParams(location.search).get('view')
createRoot(document.getElementById('root')!).render(view === 'flow' ? <Flow /> : <Marks />)
