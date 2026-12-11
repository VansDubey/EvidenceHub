const dashboardCards = [
  {
    number: "—",
    label: "Research Articles",
    detail: "Curated biomedical literature",
    icon: "01",
  },
  {
    number: "05",
    label: "Research Topics",
    detail: "Gene-disease areas to explore",
    icon: "02",
  },
  {
    number: "—",
    label: "Evidence Dossiers",
    detail: "Findings ready for review",
    icon: "03",
  },
];

function App() {
  return (
    <div className="page-shell">
      <header className="topbar">
        <a className="brand" href="#home" aria-label="EvidenceHub home">
          <span className="brand-mark" aria-hidden="true">
            E
          </span>
          <span>EvidenceHub</span>
        </a>
        <nav className="navigation" aria-label="Main navigation">
          <a className="nav-link active" href="#home">
            Overview
          </a>
          <a className="nav-link" href="#workspace">
            Workspace
          </a>
          <a className="nav-link" href="#about">
            About
          </a>
        </nav>
        <a className="topbar-action" href="#workspace">
          Explore platform <span aria-hidden="true">↗</span>
        </a>
      </header>

      <main id="home">
        <section className="hero" id="about">
          <div className="hero-copy">
            <p className="eyebrow">
              <span className="eyebrow-dot" />
              A clearer view of biomedical research
            </p>
            <h1>
              Evidence for
              <br />
              <span>better discovery.</span>
            </h1>
            <p className="hero-description">
              EvidenceHub brings biomedical literature and research findings
              together, helping researchers explore evidence and shape it into
              clear, reviewable insights.
            </p>
            <a className="primary-button" href="#workspace">
              View your workspace <span aria-hidden="true">→</span>
            </a>
            <div className="hero-note">
              <span className="note-line" />
              Built for evidence-led biomedical research
            </div>
          </div>

          <div className="hero-art" aria-label="Illustration of connected evidence">
            <div className="art-orbit orbit-outer" />
            <div className="art-orbit orbit-inner" />
            <div className="art-center">
              <div className="center-cross">+</div>
              <span>RESEARCH</span>
            </div>
            <div className="orbit-node node-top">
              <span className="node-symbol">⌕</span>
              <span>Discover</span>
            </div>
            <div className="orbit-node node-right">
              <span className="node-symbol">⌘</span>
              <span>Connect</span>
            </div>
            <div className="orbit-node node-bottom">
              <span className="node-symbol">✓</span>
              <span>Review</span>
            </div>
            <div className="orbit-node node-left">
              <span className="node-symbol">↗</span>
              <span>Evidence</span>
            </div>
            <span className="art-caption">FROM LITERATURE TO INSIGHT</span>
          </div>
        </section>

        <section className="workspace-section" id="workspace">
          <div className="section-heading">
            <div>
              <p className="section-kicker">YOUR RESEARCH SPACE</p>
              <h2>A foundation for discovery</h2>
            </div>
            <p className="section-intro">
              Your evidence workspace will grow here as the platform takes
              shape.
            </p>
          </div>

          <div className="dashboard-grid">
            {dashboardCards.map((card) => (
              <article className="dashboard-card" key={card.label}>
                <div className="card-topline">
                  <span className="card-icon">{card.icon}</span>
                  <span className="card-arrow" aria-hidden="true">
                    ↗
                  </span>
                </div>
                <p className="card-number">{card.number}</p>
                <h3>{card.label}</h3>
                <p className="card-detail">{card.detail}</p>
              </article>
            ))}
          </div>
          <p className="placeholder-note">
            <span aria-hidden="true">✳</span> Dashboard figures are placeholders
            while EvidenceHub is being built.
          </p>
        </section>
      </main>

      <footer className="footer">
        <a className="footer-brand" href="#home">
          EvidenceHub
        </a>
        <span>Biomedical research, made more navigable.</span>
        <span>Early foundation · v0.1</span>
      </footer>
    </div>
  );
}

export default App;
