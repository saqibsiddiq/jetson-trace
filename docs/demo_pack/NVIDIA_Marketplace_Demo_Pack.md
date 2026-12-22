# NVIDIA Marketplace

**Sales demo pack** · Tuesday dry run / Thursday call, 30 minutes · Run the call from this page

> **Open with this.** “You told us your engineers answer the same product questions all day, and customers email because it’s hard to choose on the website. Today we’ll ask those questions about your own products. You’ll see where each number comes from, and what happens when the datasheet doesn’t say. Is that still the right problem?”

## The situation

| | |
|---|---|
| On the call | Director of Applications Engineering and two people from Sales |
| Their problem | Repeat questions: which product fits, how two compare, where a value is |
| Who will use it | Customers on the website first, then their own Sales team |
| Also looking at | A generic chatbot vendor |
| Our goal | Agree on a pilot, an owner and a start date |

## Run the call

| Minutes | Lead | What happens | Then ask |
|---|---|---|---|
| 00–03 | Sales | Read the opening. Confirm the problem. | Is that still right? |
| 03–07 | Engineer | **Rail project (Q4).** Show the pick, then its source. | How do you answer this today? |
| 07–10 | Engineer | **One change.** Ask “What if it’s 70 °C?” The pick drops out. | Who would you send this to? |
| 10–13 | Engineer | **Frame rate (Q5).** Show that it won’t guess. | What would you test? |
| 13–16 | Engineer | **Spec lookup (Q1).** Open the datasheet page. | Which spec comes up most? |
| 16–25 | Prospect | Try their own questions. Keep Q2 and Q3 as backups. | Is that the answer you’d give? |
| 25–30 | Sales | Ask for the pilot (page 4). | Who owns it? When can we start? |

**If live AI fails** · Use the [public chat](https://jetson-trace.vercel.app). Its example questions work without AI, but not the 70 °C follow-up.

[Excel catalog](https://raw.githubusercontent.com/saqibsiddiq/jetson-trace/main/output/Rapidflare_NVIDIA_Marketplace_Catalog.xlsx) · [Setup guide](https://github.com/saqibsiddiq/jetson-trace)

---

# What they’ll see

This is a real answer to the rail project question (Q4), from the same chat you’ll use on the call.

![The chat recommends the Vecow EAC-2100, shows how it meets each requirement, and lists what to confirm with Vecow](rail_answer.png)

## What to point out

1. **It answers first.** The product comes in the first line, with the reason it still needs confirming.
2. **Every figure has a source.** Click a small number to see the datasheet value, then open that page.
3. **It says what it doesn’t know.** The “To confirm” list is what your engineer or supplier needs to answer.

*Answers are live, so the wording on the call may differ.*

---

# Five use cases, five questions

Each title opens the full recorded question, answer and sources.

### [01 / Find a spec · What is the peak AI performance of Jetson Orin NX 16GB?](https://github.com/saqibsiddiq/jetson-trace/blob/main/agent/evaluations/results/demo/Q1.md)

**157 INT8 TOPS in Super mode**, at 10–40 W. In Base mode it’s 100 TOPS, at 10–25 W. The datasheet doesn’t state sparsity for the Super figure.

**Say** · “157 is only true in Super mode. If your customer has a 25-watt limit, start from 100.”

*For distributors and Sales reps · NVIDIA Jetson Orin NX 16GB, p. 1*

### [02 / Compare two products · AGX Orin 64GB or AGX Orin Industrial?](https://github.com/saqibsiddiq/jetson-trace/blob/main/agent/evaluations/results/demo/Q2.md)

**Pick the 64GB for lower power: up to 60 W, against 75 W. Pick the Industrial for heat: its thermal plate limit is 85 °C, against 80 °C.** Memory, cores and bandwidth are the same.

**Say** · “Don’t choose on TOPS here. The two datasheets don’t state it the same way.”

*For distributors and customers · NVIDIA Jetson AGX Orin 64GB and Industrial, p. 1 of each*

### [03 / Filter by requirements · Which current systems have 8 GB, two PoE ports, CAN and −20 to 60 °C?](https://github.com/saqibsiddiq/jetson-trace/blob/main/agent/evaluations/results/demo/Q3.md)

**Shortlist two: Aetina AIB-MN33-S1 and Vecow EAC-2100. Neither is a verified match yet.** Their temperature ranges depend on power mode, so confirm that first. The other 18 fail at least one requirement.

**Say** · “From 20 products to two, and it tells you what to ask the supplier next.”

*For applications engineers · Aetina AIB-MN33-S1 and Vecow EAC-2100, pp. 1–2*

### [04 / Recommend for a project · What suits four GMSL rail cameras, 24 V, a sealed fanless cabinet, −20 to 60 °C and EN 50155, and isn’t end-of-life?](https://github.com/saqibsiddiq/jetson-trace/blob/main/agent/evaluations/results/demo/Q4.md)

**Lead with the Vecow EAC-2100. It is not a verified match yet.** Confirm cable reach, cabinet heat, power mode, certificate scope and power draw. At **70 °C** it drops out, because its limit is 65 °C.

**Say** · “It gives you a lead product and the list of what to check before you quote.”

*For website visitors · Vecow EAC-2100, p. 1, module family on p. 2*

### [05 / Know when to hand off · Can Vecow run YOLOv8 at 30 FPS on each of four 1080p feeds?](https://github.com/saqibsiddiq/jetson-trace/blob/main/agent/evaluations/results/demo/Q5.md)

**The datasheets don’t say.** Test all four streams at the target temperature.

**Say** · “It won’t guess. It tells your engineer what to test.”

*For customers and engineers · Vecow EAC-2100, pp. 1–2*

---

# Win the deal

## When they push back

| They say | You say | Then show |
|---|---|---|
| Why not ChatGPT, or the chatbot we’re looking at? | “They’re good general tools, but your team would have to build and maintain the product knowledge. Ask us both the same question and compare.” | Q4, then Q5 |
| What if it’s wrong? | “It can be. That’s why every figure links to its datasheet page. In the pilot, we score it against answers your engineers approved.” | Q1 source |
| Will it replace our engineers? | “No. It handles the repeat questions. Hard ones reach your engineers with the customer’s requirements already written down.” | Q4 at 70 °C |
| This is only 20 products. | “Yes, the 20 datasheets you sent. For one distributor, we built a catalog of over a million parts. We’d test your other datasheets in the pilot.” | Excel catalog |
| How much work is it for us? | “Very little. One of our engineers is included and connects your documents. Most customers are live within days. We’ll confirm your date once we’ve seen them.” | Proof below |
| Is our data safe? | “Yes. We’re SOC 2 Type II audited, and your content never trains shared models. You can read the report under NDA.” | Proof below |

**Don’t promise** prices, stock, delivery dates, frame rates, or certification for their exact setup. The catalog can’t back any of them.

## Proof you can quote

From Rapidflare’s published [case studies](https://www.rapidflare.ai/customers/casestudies), where the customers aren’t named.

- **Closest match:** an electronics distributor now makes technical proposals **10x faster**.
- **Fewer repeat questions:** an access-control company cut basic (Level 1) support queries by **30%**.
- **Setup and security:** [website agent](https://www.rapidflare.ai/product/website-agent) · [security](https://www.rapidflare.ai/product/security) · [compared with ChatGPT and Claude](https://www.rapidflare.ai/compare/rapidflare-vs-chatgpt-and-claude)

> **Ask for the pilot.** “Send us 20 real questions you’ve already answered, with names removed. We’ll compare our answers with your engineers’: what’s right, what’s missing and how long it took. Who should own that on your side?”

---

# Before the call

## Questions for you, our Sales rep

1. Can you share one real distributor email and the answer Engineering sent? We’d use it in the demo.
2. Which products can we recommend for new designs? Are there newer datasheets?
3. What has the chatbot vendor shown them, and what did they like?
4. What matters most to the Director? To the two Sales people?
5. Who can approve a pilot? Would it start on the website or with their Sales team?
6. Who will answer price and contract questions on the call?

## What we assumed

- The demo covers only the 20 datasheets. A product’s “active” or “end-of-life” status may have changed since.
- Website customers come first. Internal Sales can use the same answers.
- The rail project is our example. It isn’t a real customer of theirs.
- When a customer asks for a “system”, they mean a partner product, not a bare module.

## Tuesday dry run

1. The engineer starts the demo on their laptop with the PDFs available, and opens the chat.
2. Practise the call in one chat: Q4, 70 °C, Q5, Q1. Sales reads the opening and the pilot ask aloud.
3. Q4 and the 70 °C change take about 20 seconds each. Practise what to say while you wait.
4. Practise two objections each. Open the public backup link once.

## Terms you’ll hear

| Term | Meaning |
|---|---|
| TOPS | AI speed rating. Only compare figures measured the same way. |
| Sparsity | A measuring method that can raise a TOPS figure. |
| Base / Super | Two operating modes, each with its own speed and power limits. |
| GMSL | A camera connection. |
| PoE | Power over the network cable. |
| CAN | A data connection used in vehicles and machines. |
| EN 50155 | The railway standard for electronic equipment. |
| Module / System | A compute board only / a complete unit. |
