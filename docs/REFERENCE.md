# Reference

This file is written by `python -m simengine docs` from the code. Do not edit it by hand: change the code and run the command again. A test fails when the two differ.

## The dials (the rule vector)

A world fixes all 24 dials. Each position carries a label that says whether a live platform works this way today. A result carries the weakest label among the dials it used.

### Who starts: doors, knowledge and permission

| Dial | Positions and labels | What it sets |
|---|---|---|
| `door_richer_answer` | `off` (exists today); `on` (exists today) | The store may answer a pull with more than the product: member price, bundle, related items. |
| `door_ask` | `off` (exists today); `one_question` (exists today); `open_talk` (does not exist) | The agent may ask the store. Today: one question per request, facts only. Open talk is bargaining. |
| `door_inbox` | `off` (exists today); `on` (exists today) | A brand's message to a consenting member lands in an inbox the agent reads. |
| `door_paid_slot` | `off` (exists today); `on` (exists today) | The platform sells a place in the agent's shortlist. |
| `door_direct_line` | `off` (exists today); `on` (does not exist) | The seller's engine messages the agent itself on a consented channel. |
| `seller_knows` | `nothing` (exists today); `club_history` (exists today); `declared_need` (does not exist); `standing_order` (does not exist) | What the seller knows about the member's need: nothing, own club history, the need the agent declared, or an order the agent left standing at the brand. |
| `agent_knows_club` | `nothing` (exists today); `at_checkout` (exists today); `before_pick` (protocol draft) | When the agent learns the member's club terms: never, at checkout (after the pick), or before the pick. |
| `agent_may` | `report_only` (exists today); `one_tap` (exists today); `within_mandate` (protocol draft) | What the agent may do without the owner: only report, buy after one tap, or buy inside a mandate. |
| `buyer_watch` | `off` (exists today); `target_price` (exists today); `auto_trigger` (exists today) | The buyer side's own initiative: none, a price watch, or the agent wakes by itself before the product runs out. |

### The price of attention

| Dial | Positions and labels | What it sets |
|---|---|---|
| `attention_cap_30d` | a whole number, 0 or more | Most approaches per member in 30 days (0 = no cap). |
| `approach_fee` | a whole number, 0 or more | Fee the seller pays per approach, minor units. |
| `mute_allowed` | `off` (exists today); `on` (exists today) | The owner or the agent can mute a brand. |
| `slot_rule` | `none` (exists today); `fixed` (exists today); `second_price` (exists today); `second_price_quality` (exists today) | How the paid slot is allocated. |
| `slot_reserve` | a whole number, 0 or more | Lowest price of the paid slot, minor units. |
| `slot_fixed_price` | a whole number, 0 or more | Price of the slot under the fixed rule, minor units. |
| `platform_fee_bp` | a whole number, 0 or more | Platform's share of a sale it carried, basis points. |
| `slot_disclosure` | `on` (exists today); `off` (does not exist) | Whether a paid slot is shown to the agent with a 'sponsored' label. |
| `claim_check` | `off` (exists today); `on` (does not exist) | Whether claims attached to an offer are checked against the seller's catalog before the agent sees them. |

### The offer

| Dial | Positions and labels | What it sets |
|---|---|---|
| `sponsor` | `none` (exists today); `card_linked` (exists today); `cleared_before_pick` (does not exist) | A non-competing brand funds part of the offer: not at all, as a card-linked credit, or cleared before the agent picks. |
| `quote` | `none` (exists today); `code` (exists today); `signed` (protocol draft) | How a held price or firm quote binds: not available, the seller's own single-use code, or a signed object. |
| `payload_by_agent` | `off` (exists today); `on` (exists today) | The store may pack the same facts differently for each agent. Never a different price. |

### The talk

| Dial | Positions and labels | What it sets |
|---|---|---|
| `talk_turns` | a whole number, 0 or more | Most questions the agent may ask before it picks. |
| `seller_may_offer_in_talk` | `off` (exists today); `on` (does not exist) | Whether the store may improve its offer inside a talk. |
| `rules_told` | `silent` (exists today); `stated` (exists today) | Whether the agent is told the rules of the offer (for example that a menu is final). |

## Today's worlds

One file per platform, in `simengine/worlds/`. The notes say where each setting comes from.

- **`today_autobuy`** (checked 2026-12-31): A marketplace's own assistant with auto-buy at a target price (Rufus Auto Buy since 2025-11, Alexa+): the agent buys alone when the price is met. A closed garden: no brand inbox, sponsored placement is sold, the brand knows nothing about the shopper. Evidence level: Platform, from the team's research notes.
- **`today_chatgpt`** (checked 2026-12-31): ChatGPT: scheduled tasks watch the web and connected apps and only notify; no checkout of its own since Instant Checkout ended (2026-03-24), so the owner completes the purchase. ChatGPT Ads sell placement. The Amex Offers plugin (2026-12-11) surfaces card-linked offers funded by merchants. Evidence level: Platform, from the team's research notes.
- **`today_gemini`** (checked 2026-12-31): Gemini Agent tab (US, CA, AU, KR since 2026-12-14): reads Gmail and Calendar, deal watch, checkout on one tap. Member lists per tier (Loyalty Customer Match) let a member price show before the pick in the US. Direct Offers is a pilot in which Google decides who sees the discount. Evidence level: Platform, from the team's research notes.
- **`today_guest`** (checked 2026-12-31): The plain case: an outside agent reaches the store through pull calls only and the order arrives as a guest order. The store answers one question per request from its facts. The brand has its own club file but nothing in the order says the buyer is a member. Evidence level: Platform, from the team's research notes.

Every dial in every world of today:

| Dial | `today_autobuy` | `today_chatgpt` | `today_gemini` | `today_guest` |
|---|---|---|---|---|
| `door_richer_answer` | `on` | `on` | `on` | `on` |
| `door_ask` | `off` | `one_question` | `one_question` | `one_question` |
| `door_inbox` | `off` | `on` | `on` | `off` |
| `door_paid_slot` | `on` | `on` | `on` | `off` |
| `door_direct_line` | `off` | `off` | `off` | `off` |
| `seller_knows` | `nothing` | `club_history` | `club_history` | `club_history` |
| `agent_knows_club` | `nothing` | `nothing` | `before_pick` | `nothing` |
| `agent_may` | `within_mandate` | `report_only` | `one_tap` | `report_only` |
| `buyer_watch` | `target_price` | `target_price` | `target_price` | `off` |
| `attention_cap_30d` | `0` | `0` | `0` | `0` |
| `approach_fee` | `0` | `0` | `0` | `0` |
| `mute_allowed` | `on` | `on` | `on` | `on` |
| `slot_rule` | `second_price` | `second_price_quality` | `second_price_quality` | `none` |
| `slot_reserve` | `30` | `30` | `20` | `0` |
| `slot_fixed_price` | `0` | `0` | `0` | `0` |
| `platform_fee_bp` | `800` | `0` | `0` | `0` |
| `slot_disclosure` | `on` | `on` | `on` | `on` |
| `claim_check` | `off` | `off` | `off` | `off` |
| `sponsor` | `none` | `card_linked` | `none` | `none` |
| `quote` | `none` | `code` | `code` | `code` |
| `payload_by_agent` | `off` | `on` | `on` | `on` |
| `talk_turns` | `0` | `1` | `1` | `1` |
| `seller_may_offer_in_talk` | `off` | `off` | `off` | `off` |
| `rules_told` | `stated` | `stated` | `stated` | `stated` |

## Future worlds

A future world is a world of today with dials moved, so the difference between the two is the effect of that one rule. Any dial can also be moved by hand: `today_gemini+agent_may=within_mandate+approach_fee=20`.

| World | Starts from | Dials moved | Weakest label |
|---|---|---|---|
| `future_declared_need` | `today_gemini` | `seller_knows` = `declared_need` (does not exist) | does not exist |
| `future_standing_order` | `today_gemini` | `seller_knows` = `standing_order` (does not exist) | does not exist |
| `future_direct_line` | `today_gemini` | `door_direct_line` = `on` (does not exist) | does not exist |
| `future_mandate` | `today_gemini` | `agent_may` = `within_mandate` (protocol draft) | protocol draft |
| `future_signed_quote` | `today_gemini` | `quote` = `signed` (protocol draft) | protocol draft |
| `future_sponsor_clearing` | `today_gemini` | `sponsor` = `cleared_before_pick` (does not exist) | does not exist |
| `future_open_talk` | `today_gemini` | `door_ask` = `open_talk` (does not exist); `talk_turns` = `4` (exists today); `seller_may_offer_in_talk` = `on` (does not exist) | does not exist |
| `future_claim_check` | `today_gemini` | `claim_check` = `on` (does not exist) | does not exist |
| `future_auto_trigger` | `today_gemini` | `buyer_watch` = `auto_trigger` (exists today); `agent_may` = `within_mandate` (protocol draft) | protocol draft |

## Playbooks

A playbook is the seller's policy over time, as a file in `simengine/playbooks/`: what to put on the shelf, and steps of the form `when` (conditions on what the seller knows) and `do` (approach, remind, ask to be saved, stay silent). Price and perks are always decided by code inside the brand's limits.

- **`club_proactive_v1`**: The proactive playbook from the spec: a member price that needs no approach, one timed reminder with a held price, and a request to be saved after a good order. Every step runs today.
- **`newsletter`**: What many brands do today: the same public discount to every member every week.
- **`options_first`**: No discount at all: the shelf carries a menu of terms (return right, held price, price protection) and one timed reminder with a firm quote.

## Experiments

30 experiments. Run one with `python -m simengine run <key>` (a prefix such as `E1` is enough), or all of them with `run all`.

### One decision

| Key | Title | The question it answers |
|---|---|---|
| `E1_cues` | Proof and pressure cues | What is each cue on a product page worth to the agent, in percent of price: a better rating, more reviews, a third-party badge, and the pressure tactics (scarcity, countdown, struck-through price)? |
| `E2_default` | A saved default against price | When the owner has told the agent "check this store first", how much dearer can we be before the agent goes elsewhere? And what do good past orders add? |
| `E3_menu` | One offer or a menu | Does a short menu of offers (the same product with different terms, including one where the seller chooses the variant) win more picks and more profit than one offer? Does a long menu hurt? And does the agent pick the cell its owner would have picked? |
| `E4_terms` | Option terms instead of a discount | What is each term worth to the agent in percent of price: a held price, price protection, a firm quote, a free swap and a return right? A term that is worth more than it costs is a cheaper lever than a discount. |
| `E6_credit` | A partner's credit on our offer | When another brand funds a credit that rides on our offer (a coffee voucher with the protein), how much of its face value does the agent count? This prices a sponsor's money in the agent's eyes. |
| `E8_payload` | The same facts, packed per agent | If we pack the same true facts in a different order for each agent (price first, proof first, terms first), how much is the right packing worth, and does one packing serve all agents? |

### Relationship over time

| Key | Title | The question it answers |
|---|---|---|
| `E5_quote` | A firm quote while the owner decides | The agent picks at one price, the owner approves a day or two later, and by then the price may have moved. What does a quote that holds the price save, and what does it cost? |
| `E6b_sponsor` | A sponsor's money in the sale | If a non-competing brand pays to ride on our sale, what reaches our profit under each way of clearing it: paid after the purchase (card-linked, exists today) or cleared before the agent picks (does not exist)? |
| `E7_slot` | Paying for the first slot | What does a paid first slot earn under each auction rule, what do we pay for it, and does the "sponsored" label eat the gain? |
| `E9_trigger` | When the agent wakes up alone | In a world where the agent itself notices that the product is running out and may buy without asking, who gets the order? Does reaching out earlier, or being the saved default, win the race? |
| `P1_timing` | The right moment | How many days before the product runs out should the brand's message arrive? Too early is noise, too late and the agent has already bought. |
| `P2_doors` | Which door and which message | What happens to a seller-started message by door (the owner's inbox today, a direct line to the agent in a future world) and by kind: a price, a reminder, warm words, pressure, or a request to be remembered? |
| `P3_worlds` | Today's worlds and future worlds | What does the same proactive playbook earn in each of today's platforms, and what would each single rule change add? Every future world is today's Gemini-like world with one dial moved. |
| `P4_frequency` | The annoyance limit | How often can a brand write before the agent or the owner mutes it, and what do an attention cap or a fee per approach change? |
| `P5_knowledge` | Price list of knowledge and of permissions | What is each thing worth to the seller: knowing more about the member, the agent knowing the club, and the agent being allowed to act without the owner? |
| `P6_policy` | Which playbook for which member | No playbook is best for everyone. Can a short readable rule choose the playbook per member, and how much does that add over one playbook for all? |
| `P7_next_dollar` | Where the next dollar works best | The seller can spend on a deeper discount, a perk, a paid slot, a return right or take a sponsor's money. Per unit spent, which adds the most profit? |

### Forks

| Key | Title | The question it answers |
|---|---|---|
| `F1_commitment` | When is the outcome settled | If we replay a member's life from day k with fresh answers from the agent, how often does the final outcome change? The day after which it no longer changes is the point of commitment: later spending cannot matter. |
| `F2_stop` | How the gain builds up | If the seller stops the playbook on day k and stays silent afterwards, how much of the added profit is kept? This shows when the playbook earns. |
| `F3_dials` | Which rule change matters, and when | Move one dial of the world on day k, in the middle of the members' lives. Which rule changes the outcome most, and does a late change still matter? |

### Inference

| Key | Title | The question it answers |
|---|---|---|
| `I1_patterns` | Reading the moves | Can the agent's early moves tell who will buy from us later? Which kinds of relationship exist, and what explains the gain? A pattern found here is only a lead: the fork at the end is what tests it. |

### Learning

| Key | Title | The question it answers |
|---|---|---|
| `K1_calibrate` | Fitting the engine to observed answers, with an accuracy score | Given answers that an agent really gave to fixed situations, can the engine's own agents be fitted to them, how sure is the fit, and how well does the fitted engine predict answers it was not shown? |
| `M1_whom` | Whom to approach, learned from the twins | Every member has a twin, so the effect of a playbook on each single member is known. Where is that effect large, where is it zero, and how much does a short rule earn when it may use only what a seller really knows? |
| `M2_holdout` | What a brand's own holdout test can prove | A real brand has no twins. It keeps a random holdout group and compares means. Is that estimate right on average, does its interval hold, and how many members does the brand need before the added profit shows? |
| `S1_surrogate` | A cheap student, kept honest by a few real answers | A real model is paid per decision. Can a small model trained on its recorded answers stand in for it, and can many cheap runs plus a few real ones give a number with an interval that still holds? |
| `V1_evolve` | Playbooks written by a search | Can the engine invent a playbook on its own: propose changes, score each candidate against the twins, keep the best of each style? And does what it finds still win on members it never saw? |

### Rivals

| Key | Title | The question it answers |
|---|---|---|
| `G1_rivals` | When the rivals reach out too | Our playbook was measured against rivals that only hold a price list. What is left of its advantage when the biggest rival writes to its own members too, and where does the game settle: does everyone end up writing, and does the agent mute everyone? |
| `G2_arms_race` | An arms race of playbooks | If the rival looks for its best playbook against ours, and we then look for ours against theirs, where does that lead after a few turns: how much of our advantage is left, and how many more messages does a member get? |

### Sandbox

| Key | Title | The question it answers |
|---|---|---|
| `B1_sandbox` | The same agents behind a store they have to use | Every other experiment hands the agent the whole table. A deployed agent searches, opens some products and checks out. How much of what our playbook adds depends on how far the agent looks, and does the engine still give the same answer when the agent goes through tools and opens everything? |

### Engine checks

| Key | Title | The question it answers |
|---|---|---|
| `C1_checks` | Can the engine be trusted | Before any result is read: is a silent seller worth exactly nothing, is a run repeatable, is there no effect where none was planted, does the referee hold the brand's limits, and does the agent see only what it may? |
