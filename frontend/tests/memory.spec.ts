import {test,expect} from "@playwright/test";
import {randomBytes} from "node:crypto";

test("memory controls persist across reload",async({page})=>{
 test.skip(!process.env.ISOLATED_AUTH);
 await page.goto("/");
 await page.getByText("Create account").click();
 const password=randomBytes(20).toString("hex");
 await page.locator("#user").fill("mem_"+randomBytes(6).toString("hex"));
 await page.locator("#password").fill(password);
 await page.locator("#confirm").fill(password);
 await page.locator("button[type=submit]").click();
 await page.getByRole("navigation").getByLabel("Memory").click();
 const toggle=page.getByRole("switch");
 const previous=await toggle.getAttribute("aria-checked");
 await toggle.click();
 await expect(toggle).toHaveAttribute("aria-checked",String(previous!=="true"));
 await page.getByRole("button",{name:"Add memory"}).click();
 await page.getByLabel("Memory type").selectOption("preference");
 await page.getByRole("textbox",{name:"Preference"}).fill("I prefer examples.");
 await page.getByText("Save memory").click();
 await expect(page.getByText("I prefer examples.")).toBeVisible();
 await page.getByLabel("Edit Preference").click();
 await page.locator("textarea").fill("I prefer short answers.");
 await page.getByText("Save memory").click();
 await expect(page.getByText("I prefer short answers.")).toBeVisible();
 await page.reload();
 await expect(toggle).toHaveAttribute("aria-checked",String(previous!=="true"));
 await page.getByLabel("Delete Preference").click();
 await page.getByRole("button",{name:"Delete memory"}).click();
 await expect(page.getByText("No memories here yet.")).toBeVisible();
});

test("experiences link to their source and cannot be edited",async({page})=>{
 await page.route("**/api/atlas/account",r=>r.fulfill({json:{username:"Siddu",role_name:"member",permissions:["chat.ask","documents.read"],auto_memory:true,chats:[{id:"abc",title:"Pods"}],files:[]}}));
 await page.route("**/api/atlas/memories",r=>r.fulfill({json:[
  {id:"1",body:"Siddu",kind:"name",updated_at:"2026-12-31"},
  {id:"2",body:"I prefer examples.",kind:"preference",updated_at:"2026-12-30",automatic:true},
  {id:"3",body:"Question: How do I debug a pending pod?\nAnswer: Check events.",kind:"episode",source_thread:"abc",updated_at:"2026-12-29"}
 ]}));
 await page.route("**/api/atlas/thread?*",r=>r.fulfill({json:[]}));
 await page.goto("/?view=memories");
 await page.locator(".memory-item summary").click();
 await expect(page.getByText("Answer: Check events.")).toBeVisible();
 await expect(page.getByLabel("Edit Experience")).toHaveCount(0);
 await page.screenshot({path:"test-results/memories.png"});
 await page.getByText("Open source chat").click();
 await expect(page).toHaveURL(/thread=abc/);
});
