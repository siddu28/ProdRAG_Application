import {test,expect,type Page} from "@playwright/test";
async function login(page:Page,user="atlas_admin"){
 await page.goto("/");
 await page.locator("#user").fill(user);
 await page.locator("#password").fill(process.env.TEST_ADMIN_PASSWORD!);
 await page.locator("button[type=submit]").click();
 await expect(page.locator(".hero")).toContainText(user);
}
test.beforeEach(()=>test.skip(!process.env.ISOLATED_AUTH||!process.env.TEST_ADMIN_PASSWORD));

test("authorized service health view",async({page})=>{
 await login(page);
 await page.getByRole("navigation").getByLabel("My account").click();
 await page.getByRole("button",{name:"Service health"}).click();
 const panel=page.getByRole("dialog");
 await expect(panel.getByText("PostgreSQL")).toBeVisible();
 await expect(panel.getByText("No full cooldown")).toBeVisible();
 await panel.getByText("Check again").click();
 await expect(panel.getByRole("status")).toHaveText("ready");
});

test("manage membership and revoke a single session",async({page})=>{
 await login(page);
 await page.getByLabel("Administration").click();
 const row=page.locator(".directory-row").filter({hasText:"sky"});
 await expect(row).toContainText("editor");
 await expect(page.locator(".directory-row").filter({hasText:"(you)"}).getByText("Edit access")).toHaveCount(0);
 await page.screenshot({path:"test-results/admin.png",animations:"disabled"});
 await row.getByText("2 sessions").click();
 const dialog=page.getByRole("dialog");
 await dialog.getByText("Revoke",{exact:true}).first().click();
 await dialog.getByText("Confirm revocation").click();
 await expect(row).toContainText("1 session");
 await page.getByText("New department").click();
 await dialog.getByLabel("Department name").fill("Design");
 await dialog.getByText("Create department").click();
 await expect(page.locator(".receipt")).toContainText("Created Design");
 await row.getByText("Edit access").click();
 await dialog.getByLabel("Role").selectOption("manager");
 await dialog.getByLabel("Design").check();
 await dialog.getByText("Review changes").click();
 await expect(dialog).toContainText("Saving signs this user out");
 await dialog.getByText("Confirm changes").click();
 await expect(row).toContainText("manager");
 await expect(row).toContainText("Design");
 await expect(row).toContainText("0 sessions");
 await row.getByText("Edit access").click();
 await dialog.getByLabel("Account active").uncheck();
 await dialog.getByText("Review changes").click();
 await dialog.getByText("Confirm changes").click();
 await expect(row).toContainText("Disabled");
 await page.getByRole("button",{name:"Departments",exact:true}).click();
 await page.locator(".team-line").filter({hasText:"Design"}).click();
 await expect(page.locator(".directory-row")).toHaveCount(1);
 await page.getByRole("button",{name:"Permissions",exact:true}).click();
 await expect(page.locator(".matrix")).toContainText("users.manage");
 await page.setViewportSize({width:390,height:844});
 await expect(page.locator("body")).toHaveJSProperty("scrollWidth",390);
});

test("audit outcome filter and cursor paging",async({page})=>{
 await login(page);
 await page.getByLabel("Audit log").click();
 await expect(page.locator(".audit-event").first()).toContainText("account.login");
 await page.getByLabel("Outcome").selectOption("denied");
 await page.getByText("Apply filters").click();
 await expect(page.locator(".audit-event").first()).toContainText("document.share");
 await page.getByText("Older").click();
 await expect(page.locator(".audit-event")).toHaveCount(1);
 await page.locator(".audit-event summary").click();
 await expect(page.locator(".audit-info")).toContainText("Event #1");
 await page.getByText("Newer").click();
 await expect(page.locator(".audit-event")).toHaveCount(30);
});
test("viewer cannot read the admin APIs",async({page})=>{
 await login(page,"ember");
 await expect(page.getByLabel("Administration")).toHaveCount(0);
 for(const path of ["users","audit"]){
  expect(await page.evaluate(async p=>(await fetch("/api/atlas/"+p)).status,path)).toBe(403);
 }
});

test("Google link, sign-in, unlink and department invitation",async({page,context})=>{
 test.setTimeout(60000);
 let subject="synaptra.link";
 await page.route("https://accounts.google.com/gsi/client",route=>route.fulfill({contentType:"text/javascript",
  body:"window.google={accounts:{id:{initialize(o){this.options=o},renderButton(el){const b=document.createElement('button');b.innerText='Continue with Google';b.onclick=()=>this.options.callback({credential:'"+subject+":'+this.options.nonce});el.append(b)}}}}" }));
 const dialog=page.getByRole("dialog");
 const google=page.frameLocator('iframe[title="Continue with Google"]').getByText("Continue with Google");
 const profile=()=>page.getByRole("navigation").getByLabel("My account").click();
 const signOut=()=>page.getByLabel("Sign out",{exact:true}).click();
 const session=async()=> (await context.cookies()).find(c=>c.name==="atlas_session");
 await login(page);
 await profile();
 const previous=await session();
 await page.getByText("Link Google account",{exact:true}).click();
 await google.click();
 await dialog.getByLabel("Current Synaptra password").fill(process.env.TEST_ADMIN_PASSWORD!);
 const link=page.waitForResponse(r=>r.url().endsWith("/google-link"));
 await dialog.getByRole("button",{name:"Link Google account"}).click();
 expect(await (await link).json()).toEqual({ok:true});
 await expect(page.getByText(subject+"@gmail.com")).toBeVisible();
 expect((await session())?.value).not.toEqual(previous?.value);
 expect((await session())?.httpOnly).toBe(true);
 await signOut();
 await google.click();
 await expect(page.locator(".hero")).toContainText("atlas_admin");
 await profile();
 await page.getByText("Unlink Google account",{exact:true}).click();
 await dialog.getByLabel("Current Synaptra password").fill(process.env.TEST_ADMIN_PASSWORD!);
 await dialog.getByRole("button",{name:"Unlink Google account"}).click();
 await expect(page.getByText("Not linked")).toBeVisible();
 await page.getByLabel("Administration").click();
 await page.getByText("Invitations",{exact:true}).click();
 await page.getByText("Invite user",{exact:true}).click();
 subject="synaptra.invited."+Date.now();
 await dialog.getByLabel("Google email").fill(subject+"@gmail.com");
 await dialog.getByLabel("Department").selectOption({label:"Test Finance"});
 await dialog.getByLabel("Role").selectOption("editor");
 await dialog.getByText("Create invitation").click();
 const row=page.locator(".invite-row").first();
 await expect(row).toContainText("pending");
 async function readMail(){
  const list=await page.request.get("http://127.0.0.1:8025/api/v1/messages");
  const mails=(await list.json()).messages as {ID:string;To:{Address:string}[]}[];
  const match=mails.find(m=>m.To.some(t=>t.Address===subject+"@gmail.com"));
  if(!match)throw new Error("No matching message in Mailpit");
  const message=await (await page.request.get("http://127.0.0.1:8025/api/v1/message/"+match.ID)).json();
  const link=message.HTML.match(/href="(http:\/\/127\.0\.0\.1:3001\/invite#[-\w]+)"/);
  if(!link)throw new Error("No invitation URL");
  return link[1] as string;
 }
 const first=await readMail();
 await row.getByText("Revoke").click();
 await dialog.getByRole("button",{name:"Revoke invitation"}).click();
 await expect(row).toContainText("revoked");
 await row.getByText("Reissue").click();
 await dialog.getByRole("button",{name:"Reissue invitation"}).click();
 await expect(row).toContainText("pending");
 const current=await readMail();
 expect(current!==first).toBeTruthy();
 await page.screenshot({path:"test-results/invites.png"});
 await signOut();
 await google.click();
 await expect(page.getByText(/Open your invitation email/)).toBeVisible();
 await page.goto(first);
 await google.click();
 await expect(page.locator(".invite-card [role=alert]")).toContainText("latest unexpired link");
 await page.goto("/");
 await page.goto(current);
 await google.click();
 await expect(page.getByRole("heading",{name:"Review your access"})).toBeVisible();
 await expect(page.locator(".invite-card")).toContainText("Test Finance");
 await page.screenshot({path:"test-results/invite-review.png"});
 await page.getByRole("button",{name:"Accept invitation"}).click();
 await expect(page.locator(".hero")).toContainText("Test Finance");
 await expect(page.locator(".hero h1")).toHaveText("Welcome, Priya Rao.");
 await expect(page.locator("aside .person b")).toHaveText("PR");
 await expect(page.locator("aside .person")).toContainText("Priya Rao");
 await expect(page.locator(".hero")).toContainText("editor");
 await page.reload();
 await profile();
 await expect(page.getByText("Your only sign-in method.",{exact:false})).toBeVisible();
 await expect(page.locator(".profile .person")).toContainText("Priya Rao");
 await expect(page.getByRole("button",{name:"Change password"})).toHaveCount(0);
 await expect(page.getByLabel("Administration")).toHaveCount(0);
});
