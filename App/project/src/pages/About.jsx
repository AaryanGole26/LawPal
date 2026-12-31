import { Link } from "react-router-dom";
import { formatDate } from "../lib/text";
import { useLaw } from "../lib/useLaw";

export default function About() {
  const law = useLaw();
  return (
    <main id="main" className="page page--reading">
      <h1>About LawPal</h1>
      <p className="lead">
        LawPal answers questions about Indian law in plain words and shows the section behind each statement. It began as an engineering project at Vidyavardhini's
        College of Engineering and Technology, and is described in{" "}
        <a href="https://arxiv.org/abs/2502.16573" target="_blank" rel="noopener noreferrer">
          a 2025 paper on arXiv
        </a>
        .
      </p>

      <h2>How an answer is made</h2>
      <ol className="steps">
        <li>Your question is restated in the words a statute would use, because the law says “lessor” where you would say “landlord”.</li>
        <li>
          LawPal searches {law.sections.toLocaleString("en-IN")} sections of {law.acts} central Acts{law.byMeaning && ", by meaning as well as by words,"}{" "}
          and picks the few most likely to answer it.
        </li>
        <li>A language model writes the answer from those sections only, and marks which one supports each statement.</li>
        <li>Every section number in the answer is checked against the library. If one does not exist, you are warned.</li>
      </ol>

      <h2>What it does not know</h2>
      <ul>
        <li>State laws and rules. Rent, land, police and stamp duty rules differ from State to State, and LawPal has central law only.</li>
        <li>Most rules and notifications made under an Act. The ones that change a section's meaning are listed under <Link to="/changes">What changed</Link>.</li>
        <li>Your facts, beyond what you type.</li>
      </ul>
      <p>
        It can still be wrong. Read the section before relying on an answer, and see a lawyer for an arrest, a court date or a large sum. Many people can get one
        free: call legal aid on <a href="tel:15100">15100</a>.
      </p>

      <h2>Where the text comes from</h2>
      <p>
        The Acts were parsed from India Code and Gazette of India PDFs by the open{" "}
        <a href="https://github.com/GSMS-B/indian-legal-knowledge-base-json" target="_blank" rel="noopener noreferrer">
          Indian Legal Knowledge Base
        </a>{" "}
        (CC BY 4.0), then cleaned here. The text last changed on {formatDate(law.refreshed)}. It is not the official copy. That is on{" "}
        <a href="https://www.indiacode.nic.in/" target="_blank" rel="noopener noreferrer">
          India Code
        </a>
        .
      </p>

      <h2>How it stays current</h2>
      <p>
        LawPal's server looks for newer text of these Acts and switches to it if it passes a set of checks.{" "}
        {law.newsChecked &&
          "It also searches government and PRS Legislative Research pages for amendments and start dates that have not reached the text yet. "}
        No person reviews these before you see them, so each one is marked and links to its source.{" "}
        {law.checked && `The last check was on ${formatDate(law.checked.slice(0, 10))}.`}
      </p>

      <h2>Your chats</h2>
      <p>
        Without an account, chats are kept in this browser and nowhere else. With one, they are saved to your account and only you can read them. Either way, your
        question and the recent part of the chat are sent to Groq, which runs the language model. Leave out names, account numbers and ID numbers. You can delete a
        chat at any time.
      </p>
    </main>
  );
}
