import Link from "next/link";
import s from "@/app/product/product.module.css";
import { Brand } from "@/components/Brand";
import { Footer } from "@/components/Footer";
import { PAGES } from "@/lib/site";

export const metadata = { title: "Privacy · Twicewrit" };

export default function Page() {
  return (
    <div id={s.product}>
      <div className={s.bar}><div><Link href="/"><Brand /></Link><div className={s.links}><Link href="/product">Product</Link></div></div></div>
      <article className={s.prose}>
        <h1>Privacy</h1>
        {PAGES ? (
          <>
            <h2>This website</h2>
            <p>This site has no analytics, advertising or cookies, and it does not store anything you do here. Your browser remembers whether you chose light or dark.</p>
            <p>It is hosted on GitHub Pages, so GitHub receives technical data such as your network address. <a href="https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement">GitHub privacy statement</a></p>
            <h2>When you request early access</h2>
            <p>Your request is sent from your own email or GitHub account, and only when you send it. GitHub issues are public. Email is used only to reply about early access.</p>
            <h2>When you run Twicewrit</h2>
            <p>Accounts, tickets and ledger entries stay in the local sign-in service and database on the computer running it.</p>
          </>
        ) : (
          <>
            <h2>When you request early access</h2>
            <p>We store the name, email address, company and message you enter, and when you sent them. They go into the database of the computer running this site. They are used only to reply about early access.</p>
            <p>Your network address is held in memory for up to an hour to stop repeated submissions. It is not saved with your request.</p>
            <h2>When you use Twicewrit</h2>
            <p>Accounts, tickets and ledger entries stay in the local sign-in service and database. The demo uses fictional companies and people.</p>
            <h2>In your browser</h2>
            <p>The site remembers whether you chose light or dark, and keeps your session until you close the tab. It has no analytics, advertising or third-party cookies.</p>
            <h2>Removing your request</h2>
            <p>Ask whoever runs this copy of Twicewrit, and they can delete it by email address.</p>
          </>
        )}
      </article>
      <Footer />
    </div>
  );
}
