# Abbreviations

> Auto-maintained by MAInu (`MAInu/scripts/update-abbreviations.py`). New abbreviations found in
> the project's Markdown files are added automatically. Confirm each expansion against the context
> in which the abbreviation is actually used — never guess from the letters. Method:
> `MAInu/BeST/list-of-abbreviations.md`.

| Abbreviation | Expansion | Note |
|---|---|---|
| A2A | Agent-to-Agent | agent protocol comparison (Task #0090) |
| ADR | Architecture Decision Record | governance/adr/ |
| AI | Artificial Intelligence |  |
| API | Application Programming Interface |  |
| ASGI | Asynchronous Server Gateway Interface | FastAPI middleware (security_headers.py, Task #0039) |
| BeST | Beschleunigte Softwaretechnik (MAInu best practices) | MAInu/BeST/ |
| BMAD | Breakthrough Method of Agile AI-Driven Development | BeST bmad-method (framework context) |
| BSI | Bundesamt für Sicherheit in der Informationstechnik (German Federal Office for Information Security) | Art. 14 CSIRT coordinator for Germany (doc/security/cra-compliance-check.md) |
| CD | Continuous Delivery / Continuous Deployment |  |
| CDN | Content Delivery Network | Web UI uses no external assets (Task #0012) |
| CE | Conformite Europeenne (CE marking) | CRA conformity (doc/security/) |
| CI | Continuous Integration |  |
| CLI | Command-Line Interface |  |
| CMD | Command (Dockerfile instruction) |  |
| CNA | CVE Numbering Authority | CVE-request path for security fixes (doc/security/cra-compliance-check.md) |
| CORS | Cross-Origin Resource Sharing | Web UI and management API share one origin - no CORS needed (Task #0016) |
| CPU | Central Processing Unit | docker-compose resource limits |
| CRA | Cyber Resilience Act (Regulation (EU) 2024/2847) |  |
| CRUD | Create, Read, Update, Delete | account CRUD (management API) |
| CSIRT | Computer Security Incident Response Team | Art. 14 reporting recipient (doc/security/cra-compliance-check.md) |
| CSP | Content Security Policy |  |
| CSS | Cascading Style Sheets | Web UI inline styles (Task #0012) |
| CVD | Coordinated Vulnerability Disclosure |  |
| CVE | Common Vulnerabilities and Exposures |  |
| CVSS | Common Vulnerability Scoring System |  |
| CWD | Current Working Directory |  |
| DAST | Dynamic Application Security Testing | optional OWASP ZAP baseline in pipelines |
| DB | Database | mermaid store nodes (ARCHITECTURE) |
| DoC | Declaration of Conformity | EU CRA Art. 19 (doc/security/eu-declaration-of-conformity.md) |
| DOM | Document Object Model | Web UI XSS defense (Task #0012) |
| DoS | Denial of Service |  |
| ENISA | European Union Agency for Cybersecurity | Art. 14 single reporting platform (doc/security/) |
| ENV | Environment variable |  |
| EU | European Union |  |
| FOSS | Free and Open-Source Software | CRA scope question (doc/security/cra-compliance-check.md) |
| GDPR | General Data Protection Regulation |  |
| GPU | Graphics Processing Unit | Betriebshandbuch: no GPU needed (no inference) |
| GUI | Graphical User Interface |  |
| HSM | Hardware Security Module | CRA product classes (doc/security/cra-compliance-check.md) |
| HSTS | HTTP Strict Transport Security |  |
| HTML | HyperText Markup Language | Web UI page (Task #0012) |
| HTTP | HyperText Transfer Protocol | provider base URLs |
| HTTPS | HyperText Transfer Protocol Secure |  |
| IaC | Infrastructure as Code | trivy config scans |
| ID | Identifier |  |
| IDE | Integrated Development Environment | README intro: IDE clients connect through the proxy |
| IDS | Intrusion Detection System | CRA product classes (doc/security/) |
| IEC | International Electrotechnical Commission |  |
| IP | Internet Protocol | host address for providers (Docker docs) |
| IPS | Intrusion Prevention System | CRA product classes (doc/security/) |
| ISO | International Organization for Standardization |  |
| JS | JavaScript | Web UI vanilla JS (Task #0012) |
| JSON | JavaScript Object Notation |  |
| KB | Kilobyte |  |
| KI | Künstliche Intelligenz (German: Artificial Intelligence) | Betriebshandbuch (KI-Agenten) |
| KISS | Keep It Simple, Stupid |  |
| KRITIS | Kritische Infrastrukturen (Critical Infrastructure, Germany) | BeST hint context, not project scope |
| LAN | Local Area Network | host LAN IP for providers (Docker docs) |
| LLM | Large Language Model |  |
| MB | Megabyte | docker-compose mem_limit (512 MB) |
| MCP | Model Context Protocol | LiteLLM and Kong gateway comparison (Task #0090) |
| MFA | Multi-Factor Authentication |  |
| MIT | Massachusetts Institute of Technology (MIT License) | software license name in the comparison (Task #0090) |
| MR | Merge Request |  |
| MTPLX | mtplx - local LLM runtime (provider slug) | provider adapter list (REQ-001, README) |
| NAT | Network Address Translation | bridge docs: local providers behind NAT (Task #0015) |
| NIS2 | Network and Information Security Directive 2 |  |
| OpenAI | OpenAI (company; name of the OpenAI-compatible API standard) | /v1 OpenAI-compatible API (README, marketing overview Task #0047) |
| ORM | Object-Relational Mapping | rejected option in ADR-0001 |
| OS | Operating System |  |
| OSV | Open Source Vulnerabilities (osv.dev) |  |
| OWASP | Open Worldwide Application Security Project |  |
| PAM | Privileged Access Management | CRA product classes (doc/security/) |
| PDF | Portable Document Format |  |
| PEP | Python Enhancement Proposal | pyproject metadata (PEP 639 license) |
| PGP | Pretty Good Privacy | security.txt Encryption field (RFC 9116) |
| PID | Process Identifier |  |
| PII | Personally Identifiable Information | guardrail comparison (Task #0090) |
| PNG | Portable Network Graphics |  |
| POSIX | Portable Operating System Interface | file permission modes |
| PP | Prompt processing | provider `usage.prompt_tokens` (Task #0087) |
| PR | Pull Request |  |
| PyPI | Python Package Index |  |
| PYSEC | Python Security advisory database (PyPA) | pip-audit advisory ids (LEARNING.md) |
| PyYAML | Python YAML binding (package name) | pipelines |
| RED | Radio Equipment Directive | not applicable (no radio equipment) |
| REQ | Requirement (project requirement id, REQ-NNN) | REQUIREMENT.md |
| REST | Representational State Transfer |  |
| RFC | Request for Comments | RFC 2119 keywords; RFC 9116 security.txt (Task #0040) |
| RGBA | Red, Green, Blue, Alpha (colour channels) |  |
| RPC | Remote Procedure Call | OpenCode typed plugin RPC (Task #0073) |
| SAST | Static Application Security Testing |  |
| SBOM | Software Bill of Materials | CycloneDX |
| SCA | Software Composition Analysis |  |
| SCIM | System for Cross-domain Identity Management | LiteLLM Enterprise comparison (Task #0090) |
| SDK | Software Development Kit | LiteLLM Python SDK comparison (Task #0090) |
| SHA | Secure Hash Algorithm | SHA-256 key hashes |
| SIEM | Security Information and Event Management | CRA product classes (doc/security/) |
| SPDX | Software Package Data Exchange |  |
| SQL | Structured Query Language |  |
| SSE | Server-Sent Events | buffered provider usage responses (Task #0087) |
| SSH | Secure Shell | rejected bridge option in ADR-0003 |
| SSO | Single Sign-On | LiteLLM Enterprise comparison (Task #0090) |
| SSRF | Server-Side Request Forgery |  |
| STD | Standard (governance rule id, STD-NNN) | MAInu/governance |
| STRIDE | Spoofing, Tampering, Repudiation, Information disclosure, Denial of service, Elevation of privilege |  |
| SVG | Scalable Vector Graphics |  |
| TBD | To Be Defined |  |
| TDD | Test-Driven Development |  |
| TG | Token generated | provider `usage.completion_tokens` (Task #0087) |
| TLS | Transport Layer Security |  |
| TUI | Terminal User Interface | OpenCode plugin form (Task #0073) |
| UA | User-Agent |  |
| UI | User Interface |  |
| URI | Uniform Resource Identifier | security.txt Contact/Encryption/Policy fields (Task #0040) |
| URL | Uniform Resource Locator |  |
| UTC | Coordinated Universal Time |  |
| UX | User Experience |  |
| VO | Verordnung (German: regulation) | Betriebshandbuch glossary (VO (EU) 2024/2847) |
| VPN | Virtual Private Network | CRA product classes (doc/security/) |
| WS | WebSocket | WS /bridge endpoint (Task #0015) |
| WSL | Windows Subsystem for Linux |  |
| WWW | World Wide Web | WWW-Authenticate header |
| XDG | XDG Base Directory Specification | XDG_CONFIG_HOME selects the user configuration directory (Task #0072) |
| XML | Extensible Markup Language |  |
| XSS | Cross-Site Scripting | Web UI esc() defense (Task #0012) |
| YAGNI | You Aren't Gonna Need It |  |
| YAML | YAML Ain't Markup Language |  |
| ZAP | Zed Attack Proxy (OWASP ZAP) | DAST baseline in pipelines |
