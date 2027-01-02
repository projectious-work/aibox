# EU obligations checklist

## Purpose and scope

This standard helps to find out early which duties of two EU laws a product
touches, and which company rules already produce the evidence. It covers the
Cyber Resilience Act (CRA, [Regulation (EU) 2024/2847](https://eur-lex.europa.eu/eli/reg/2024/2847/oj))
and the transparency duties of the AI Act
([Regulation (EU) 2024/1689](https://eur-lex.europa.eu/eli/reg/2024/1689/oj),
Article 50, as amended by
[Regulation (EU) 2026/1744](http://data.europa.eu/eli/reg/2026/1744/oj)).

The checklist is informative and shows the law as read on 2026-12-24. It is
not legal advice and not complete: other laws, such as data protection and
accessibility law, are outside it.

## Principles

- **EUO-001** This checklist, and any statement derived from it, MUST NOT
  claim that a product conforms to a law. A person decides whether a duty
  applies, with legal advice where the answer is not obvious.
- **EUO-002** An agent MUST NOT submit a report to an authority. It prepares
  the facts; a person decides and submits.

## Rules

- **EUO-003** A product that is offered on the EU market in the course of a
  commercial activity, or that gives people in the EU access to an AI system,
  SHOULD answer both checklists before its first release and again when its
  business model, its distribution, or its AI functions change.
- **EUO-004** Each row gets one answer: `applies` with a link to the evidence,
  `does not apply` with the reason, or `open` with an owner and a date. The
  answers live in the product's documentation with the date and the person who
  decided. Internal legal assessments stay out of public repositories.

### Cyber Resilience Act

First question: is it a product with digital elements that is placed on the
market? Open-source software is placed on the market only when it is supplied
in the course of a commercial activity, for example for a price or as a paid
edition. A legal person that supports such software without monetising it can
be an open-source software steward with lighter duties
([Commission guidance](https://eur-lex.europa.eu/eli/C/2026/6013)). A web
application used only through a browser is generally not such a product.

| Duty of the manufacturer | Source | From | Company rules that contribute |
|---|---|---|---|
| Report an actively exploited vulnerability, or a severe incident that affects the product's security: early warning within 24 hours of becoming aware, notification within 72 hours. Final report: for a vulnerability, 14 days after a fix is available; for an incident, one month after the notification. Reports go through the [single reporting platform](https://digital-strategy.ec.europa.eu/en/policies/cra-reporting). Covers products already on the market. | Art. 14 | 2026-09-11 | `OPS-016` |
| Inform affected users about the vulnerability or incident and what they can do. | Art. 14(8) | 2026-09-11 | `SEC-026` |
| Set a support period of at least five years, or the expected time of use if that is shorter, and state its end date at purchase. | Art. 13(8), 13(19) | 2027-12-11 | `DOC-047` |
| Check third-party components with due diligence, and report vulnerabilities found in them to their maintainer. | Art. 13(5), 13(6) | 2027-12-11 | `SSC-002`, `SSC-031`, `SSC-032` |
| Keep a machine-readable software bill of materials. | Annex I, Part II (1) | 2027-12-11 | `SSC-014` |
| Fix vulnerabilities without delay, test security regularly, and distribute security updates securely and generally free of charge. | Annex I, Part II (2), (3), (7), (8) | 2027-12-11 | `SSC-028`, `SEC-025`, `SSC-013` |
| Publish fixed vulnerabilities, a disclosure policy, and a contact address. | Annex I, Part II (4) to (6), Art. 13(17) | 2027-12-11 | `DOC-047`, `SEC-026` |
| Keep the technical documentation for at least 10 years, and each security update available for at least 10 years. | Art. 13(9), 13(13) | 2027-12-11 | `VER-040` |

- **EUO-005** Where the reporting duty applies, the runbook (`OPS-016`) or,
  without a deployed instance, the internal release documentation SHOULD name
  who decides and who submits the report, the access to the reporting platform,
  and how the 24 hours are met on weekends and holidays.

### AI Act: transparency

| Duty | Who | Source | From | Company rules that contribute |
|---|---|---|---|---|
| Tell people that they interact with an AI system, unless it is obvious. | Provider | Art. 50(1) | 2026-08-02 | `ABL-016`, `ABL-017`, `ABL-018` |
| Mark generated audio, images, video, and text in a machine-readable way. | Provider | Art. 50(2) | 2026-08-02; for systems on the market before that date 2026-12-02 | none |
| Inform people who are exposed to emotion recognition or biometric categorisation. | Deployer | Art. 50(3) | 2026-08-02 | none |
| Disclose deepfakes, and generated text that informs the public on matters of public interest. Text that a person reviewed and takes responsibility for is exempt. | Deployer | Art. 50(4) | 2026-08-02 | `ABL-018` |

The information is clear, accessible, and given at the latest at the first
interaction (Art. 50(5)). The duties for high-risk AI systems are not part of
this checklist; a product that decides about people, for example in hiring,
credit, or education, needs a legal check of its own.

## Verification

- **EUO-006** Release preparation of a product under `EUO-003` SHOULD check
  that no row is unanswered and that no `open` row is past its date.
- **EUO-007** The owner of the standards SHOULD compare the tables with the
  laws before each minor or major release of the standards and update the date
  in `## Purpose and scope`.

## Agent briefing

> Checklist for products offered in the EU, not legal advice. Cyber Resilience
> Act: report exploited vulnerabilities within 24 hours, support period, SBOM,
> updates. AI Act Article 50: say that it is an AI, mark generated content.
> Answer each row `applies`, `does not apply`, or `open`. A person decides and
> submits reports; never claim conformity.
