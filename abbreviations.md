# Abbreviations

> Auto-maintained by MAInu (`MAInu/scripts/update-abbreviations.py`). New abbreviations found in
> the project's Markdown files are added automatically. Confirm each expansion against the context
> in which the abbreviation is actually used — never guess from the letters. Method:
> `MAInu/BeST/list-of-abbreviations.md`.

| Abbreviation | Expansion | Note |
|---|---|---|
| ADR | Architecture Decision Record | governance/adr/ |
| AI | Artificial Intelligence |  |
| API | Application Programming Interface |  |
| BeST | Beschleunigte Softwaretechnik (MAInu best practices) | MAInu/BeST/ |
| BMAD | Breakthrough Method of Agile AI-Driven Development | BeST bmad-method (framework context) |
| CD | Continuous Delivery / Continuous Deployment |  |
| CDN | Content Delivery Network | Web UI uses no external assets (Task #0012) |
| CI | Continuous Integration |  |
| CLI | Command-Line Interface |  |
| CORS | Cross-Origin Resource Sharing | Web UI and management API share one origin - no CORS needed (Task #0016) |
| CPU | Central Processing Unit | docker-compose resource limits |
| CRA | Cyber Resilience Act (Regulation (EU) 2024/2847) |  |
| CRUD | Create, Read, Update, Delete | account CRUD (management API) |
| CSS | Cascading Style Sheets | Web UI inline styles (Task #0012) |
| DAST | Dynamic Application Security Testing | optional OWASP ZAP baseline in pipelines |
| DB | Database | mermaid store nodes (ARCHITECTURE) |
| DOM | Document Object Model | Web UI XSS defense (Task #0012) |
| EU | European Union |  |
| GDPR | General Data Protection Regulation |  |
| GPU | Graphics Processing Unit | Betriebshandbuch: no GPU needed (no inference) |
| GUI | Graphical User Interface |  |
| HTML | HyperText Markup Language | Web UI page (Task #0012) |
| HTTP | HyperText Transfer Protocol | provider base URLs |
| HTTPS | HyperText Transfer Protocol Secure |  |
| IaC | Infrastructure as Code | trivy config scans |
| IDE | Integrated Development Environment | README intro: IDE clients connect through the proxy |
| IP | Internet Protocol | host address for providers (Docker docs) |
| JS | JavaScript | Web UI vanilla JS (Task #0012) |
| JSON | JavaScript Object Notation |  |
| KI | Künstliche Intelligenz (German: Artificial Intelligence) | Betriebshandbuch (KI-Agenten) |
| KISS | Keep It Simple, Stupid |  |
| KRITIS | Kritische Infrastrukturen (Critical Infrastructure, Germany) | BeST hint context, not project scope |
| LAN | Local Area Network | host LAN IP for providers (Docker docs) |
| LLM | Large Language Model |  |
| MB | Megabyte | docker-compose mem_limit (512 MB) |
| NAT | Network Address Translation | bridge docs: local providers behind NAT (Task #0015) |
| NIS2 | Network and Information Security Directive 2 |  |
| ORM | Object-Relational Mapping | rejected option in ADR-0001 |
| OS | Operating System |  |
| OWASP | Open Worldwide Application Security Project |  |
| PDF | Portable Document Format |  |
| PNG | Portable Network Graphics |  |
| POSIX | Portable Operating System Interface | file permission modes |
| PYSEC | Python Security advisory database (PyPA) | pip-audit advisory ids (LEARNING.md) |
| PyYAML | Python YAML binding (package name) | pipelines |
| RED | Radio Equipment Directive |  |
| REQ | Requirement (project requirement id, REQ-NNN) | REQUIREMENT.md |
| REST | Representational State Transfer |  |
| RFC | Request for Comments | RFC 2119 requirement keywords |
| SAST | Static Application Security Testing |  |
| SBOM | Software Bill of Materials | CycloneDX |
| SHA | Secure Hash Algorithm | SHA-256 key hashes |
| SSE | Server-Sent Events | not used (buffered forwarding, no streaming) |
| SSH | Secure Shell | rejected bridge option in ADR-0003 |
| STD | Standard (governance rule id, STD-NNN) | MAInu/governance |
| SVG | Scalable Vector Graphics |  |
| TBD | To Be Defined |  |
| TLS | Transport Layer Security |  |
| UI | User Interface |  |
| URL | Uniform Resource Locator |  |
| VO | Verordnung (German: regulation) | Betriebshandbuch glossary (VO (EU) 2024/2847) |
| WS | WebSocket | WS /bridge endpoint (Task #0015) |
| WSL | Windows Subsystem for Linux |  |
| WWW | World Wide Web | WWW-Authenticate header |
| XML | Extensible Markup Language |  |
| XSS | Cross-Site Scripting | Web UI esc() defense (Task #0012) |
| YAGNI | You Aren't Gonna Need It |  |
| YAML | YAML Ain't Markup Language |  |
| ZAP | Zed Attack Proxy (OWASP ZAP) | DAST baseline in pipelines |
