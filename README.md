# CA-skills

Skills that let an AI agent do the repetitive, deterministic parts of a debate CA team's work. They are plain `SKILL.md` instructions plus Python scripts, so any agent that can read files and run commands can use them.

| Skill | What it does | You provide |
|---|---|---|
| [`auto-cv-ia-scoring`](auto-cv-ia-scoring/SKILL.md) | Speaking, judging and combined CV scores for IA applicants | The application responses sheet (names and listed tournaments) |
| [`ia-budget`](ia-budget/SKILL.md) | Recommended funding offers | Funding asks, round availability, your ratings, CV scores, the budget |
| [`adj-feedback`](adj-feedback/SKILL.md) | Feedback sorted by source, adjusted for harsh and generous sources, outliers flagged | A tab and a CA account's API token |

They inform the CA team's judgment and do not replace it.

## Setup

You need an AI agent that can run commands and reach the internet (Claude Code, Codex and similar; an ordinary chat window is not enough), and Python 3.9 or newer. There is nothing else to install.

Open your agent and paste:

> Set up the skills from https://github.com/arjun-ra04/CA-skills. Clone the repo, read the code and tell me what it does, then copy the three skill folders into your skills directory. Run the tests.

To do it by hand:

```sh
git clone https://github.com/arjun-ra04/CA-skills
cd CA-skills
python3 -m unittest discover -s tests

mkdir -p ~/.claude/skills        # Claude Code. Codex: ~/.agents/skills
cp -R auto-cv-ia-scoring ia-budget adj-feedback ~/.claude/skills/
```

Restart the agent afterwards. If your agent has no skills directory, tell it to read the relevant `SKILL.md` in this repo and follow it.

## Use

IA applications usually arrive through a Google Form into a Google Sheet. Give the agent access to that sheet (through a Google Sheets connector, or download it as CSV), then ask in ordinary language, for example:

- "Score the IA applicants in our Google Form responses sheet: <link>."
- "Recommend IA funding offers from that sheet. The budget is 12,000 EUR."
- "Analyse the feedback on https://yourtab.example/slug."

For feedback, set the token in your terminal **before** starting the agent, and do not paste it into the chat. It is on your Tabbycat account's change-password page.

```sh
export TABBYCAT_TOKEN=your-token
```

## Before you rely on it

- **CV scoring** implements Andrew Chen's [Auto Debating CVs](https://docs.google.com/document/d/1d-ZcQPN1g3_g94LtyjTSj5jMjukHiQktCRu5U-lKqWc) method (BP version) and uses his tournament classes and list of tabs. It is an independent implementation and may differ from the official outputs. By default it reads only the tabs each applicant listed; `--full` searches the whole list and takes much longer.
- **Name matching** misses spellings you have not given it, and closed or deleted tabs cannot be scored. A missing result does not mean a claim is false.
- **Feedback analysis** has been tested on invented data only, not yet on a live tab.

## Privacy

Applications, funding asks and feedback are confidential. These scripts save data on your computer, but whatever your agent reads is sent to its AI provider. Check that your equity and data policies allow this. Feedback output uses codes in place of names, which is not full anonymisation. Never commit tournament data to this repository.
