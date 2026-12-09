import type { ResolvedPanel } from '../api'
import { splitDocument } from '../lib'
import { Markdown } from '../ui'
import { PanelCard } from './panels'

/** A run's markdown document, with its ```panel blocks replaced by the resolved panels. */
export function DocumentView({ document, panels, compact }: { document: string; panels: ResolvedPanel[]; compact?: boolean }) {
  const parts = splitDocument(document)
  return (
    <div className="space-y-4">
      {parts.map((p, i) =>
        p.kind === 'md' ? (
          <Markdown key={i} className={compact ? 'prose-sm' : 'prose-base'}>
            {p.text}
          </Markdown>
        ) : panels[p.index] ? (
          <PanelCard key={i} panel={panels[p.index]} />
        ) : (
          <div key={i} className="rounded-lg border border-dashed border-stone-300 p-3 text-xs text-stone-500">
            Panel #{p.index + 1} was not resolved.
          </div>
        ),
      )}
    </div>
  )
}
