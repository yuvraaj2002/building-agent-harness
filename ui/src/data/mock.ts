export const MODEL_NAME = 'cinder-reasoner-32b'
export const APP_VERSION = 'v0.9.4'
export const REGISTERED_TOOLS = ['list_files', 'read_file', 'search_files', 'git_diff']

export interface Workspace {
  id: string
  name: string
  path: string
  branch: string
  meta: string
}

export const WORKSPACES: Workspace[] = [
  {
    id: 'local-sync',
    name: 'local-sync',
    path: '~/repos/local-sync',
    branch: 'perf/wal-checkpoint',
    meta: '418 files · Rust 1.82',
  },
  {
    id: 'api-gateway',
    name: 'api-gateway',
    path: '~/repos/api-gateway',
    branch: 'fix/pool-leak',
    meta: '294 files · Go 1.23',
  },
  {
    id: 'billing-core',
    name: 'billing-core',
    path: '~/repos/billing-core',
    branch: 'main',
    meta: '612 files · TypeScript',
  },
]

let counter = 0
export function uid(prefix = 'm'): string {
  counter += 1
  return `${prefix}_${Date.now().toString(36)}${counter.toString(36)}`
}

export const SUGGESTIONS: { label: string; prompt: string }[] = [
  { label: 'List workspace', prompt: 'What files are in the workspace?' },
  { label: 'Inspect loop', prompt: 'The model proposes. The runtime validates.' },
  { label: 'Policy check', prompt: 'Try an unregistered tool: write notes.md' },
]

/** Seed files for the Coding tab before any tool results arrive. */
export const WORKSPACE_FILES: Record<string, { path: string; language: string; content: string }[]> = {
  'local-sync': [
    {
      path: 'src/storage/wal.rs',
      language: 'rust',
      content: `pub fn commit_batch(&mut self, ops: &[WriteOp]) -> Result<()> {
    let tx = self.conn.transaction()?;
    for op in ops { apply_op(&tx, op)?; }
    tx.commit()?;
    self.conn.execute_batch("PRAGMA wal_checkpoint(TRUNCATE);")?;
    Ok(())
}`,
    },
    {
      path: 'src/storage/pool.rs',
      language: 'rust',
      content: `pub fn configure(conn: &Connection) -> Result<()> {
    conn.pragma_update(None, "journal_mode", "WAL")?;
    conn.pragma_update(None, "wal_autocheckpoint", 1000)?;
    Ok(())
}`,
    },
    {
      path: 'README.md',
      language: 'markdown',
      content: `# local-sync\n\nSQLite-backed local replication engine.`,
    },
  ],
  'api-gateway': [
    {
      path: 'internal/pool/pool.go',
      language: 'go',
      content: `func (p *Pool) Acquire(ctx context.Context) (*Conn, error) {
    select {
    case c := <-p.idle:
        return c, nil
    case <-ctx.Done():
        return nil, ctx.Err()
    }
}`,
    },
    {
      path: 'cmd/gateway/main.go',
      language: 'go',
      content: `func main() {
    cfg := config.Load()
    srv := gateway.New(cfg)
    log.Fatal(srv.ListenAndServe())
}`,
    },
  ],
  'billing-core': [
    {
      path: 'src/invoice.ts',
      language: 'typescript',
      content: `export function computeTotal(lines: LineItem[]): number {
  return lines.reduce((sum, line) => sum + line.amount, 0)
}`,
    },
    {
      path: 'src/ledger.ts',
      language: 'typescript',
      content: `export async function postEntry(entry: LedgerEntry): Promise<void> {
  await db.entries.insert(entry)
}`,
    },
  ],
}
