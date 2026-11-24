from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from docx.enum.section import WD_SECTION
from PIL import Image, ImageDraw, ImageFont
from pathlib import Path

ROOT = Path(r'C:\Users\HP\OneDrive\Desktop\web_projesi')
WORK = ROOT / 'docx_work'
SRC = WORK / 'reference-template.docx'
OUT = ROOT / 'Online_Accounting_System_Interim_Report.docx'
DIAGRAM = WORK / 'architecture.png'

# Create a compact, editable-report architecture figure.
W,H=1500,720
im=Image.new('RGB',(W,H),'white'); dr=ImageDraw.Draw(im)
try:
    font=ImageFont.truetype(r'C:\Windows\Fonts\arial.ttf',30)
    small=ImageFont.truetype(r'C:\Windows\Fonts\arial.ttf',24)
    titlef=ImageFont.truetype(r'C:\Windows\Fonts\arialbd.ttf',36)
except Exception:
    font=small=titlef=ImageFont.load_default()
colors=['#E8F3EF','#EAF0F7','#F4F0E6','#F3EAF4']
boxes=[(80,170,430,390),(570,170,920,390),(1060,170,1420,390),(570,500,920,650)]
labels=[('Browser Interface','HTML • CSS • JavaScript','Hash-based module navigation'),('Flask Application','Authentication • validation • API','Business-scoped operations'),('SQLite Database','Relational records • constraints','Amounts stored as integer cents'),('Report Generation','ReportLab PDF • CSV exports','Invoices and financial summaries')]
for (x1,y1,x2,y2),col,(head,line1,line2) in zip(boxes,colors,labels):
    dr.rounded_rectangle((x1,y1,x2,y2),radius=22,fill=col,outline='#24765F',width=4)
    dr.text((x1+22,y1+24),head,font=titlef,fill='#20372F')
    dr.text((x1+22,y1+92),line1,font=small,fill='#34433D')
    dr.text((x1+22,y1+145),line2,font=small,fill='#34433D')
# Arrows between UI, API and DB
for start,end in [((430,275),(570,275)),((920,275),(1060,275)),((745,390),(745,500))]:
    dr.line((*start,*end),fill='#24765F',width=7)
    if start[1]==end[1]:
        ex,ey=end; dr.polygon([(ex,ey),(ex-18,ey-12),(ex-18,ey+12)],fill='#24765F')
    else:
        ex,ey=end; dr.polygon([(ex,ey),(ex-12,ey-18),(ex+12,ey-18)],fill='#24765F')
dr.text((500,75),'Online Accounting System: high-level architecture',font=titlef,fill='#20372F')
im.save(DIAGRAM)

doc=Document(str(SRC))
body=doc._element.body
# Retain the cover and both section-break paragraphs, which carry the template's headers and numbering.
first_break=doc.paragraphs[9]._p
second_break=doc.paragraphs[50]._p
final_sectpr=body.sectPr
# Update cover text without disturbing logo/formatting runs.
def replace_cell(cell, text):
    p=cell.paragraphs[0]
    if p.runs:
        p.runs[0].text=text
        for r in p.runs[1:]: r.text=''
    else: p.add_run(text)
replace_cell(doc.tables[0].cell(9,0),'ONLINE ACCOUNTING SYSTEM')
for i in range(2,5):
    replace_cell(doc.tables[1].cell(i,0),'STUDENT NUMBER: ________   NAME: ________')
replace_cell(doc.tables[2].cell(0,0),'NOVEMBER')
replace_cell(doc.tables[2].cell(1,0),'2026')
# Delete all original instructional body content but retain cover, section breaks and final section properties.
keep=set()
for child in list(body):
    if child is first_break or child is second_break or child is final_sectpr:
        keep.add(child)
# All children before and including first section break belong to the institutional cover.
for child in list(body):
    if child is first_break: break
    keep.add(child)
for child in list(body):
    if child not in keep:
        body.remove(child)
# Remove the front-matter/main-text section separator temporarily; it will be restored after new front matter.
body.remove(second_break)

# Set a restrained, readable academic base while keeping the template's typography and page geometry.
normal=doc.styles['Normal']
normal.font.name='Times New Roman'; normal.font.size=Pt(10.5); normal.font.color.rgb=RGBColor(35,35,35)
normal._element.rPr.rFonts.set(qn('w:eastAsia'),'Times New Roman')
normal.paragraph_format.space_after=Pt(6); normal.paragraph_format.line_spacing=1.12
for nm,size in [('Heading 1',14),('Heading 2',11.5),('Heading 3',10.5)]:
    s=doc.styles[nm]; s.font.name='Times New Roman'; s.font.size=Pt(size); s.font.bold=True; s.font.color.rgb=RGBColor(29,94,74)
    s._element.rPr.rFonts.set(qn('w:eastAsia'),'Times New Roman')
    s.paragraph_format.keep_with_next=True; s.paragraph_format.space_before=Pt(11 if nm=='Heading 1' else 7); s.paragraph_format.space_after=Pt(4)

# Utility writers. All generated content is appended in order; section boundary is repositioned below.
def para(text='', style='Normal', align=None, bold_prefix=None, italic=False):
    p=doc.add_paragraph(style=style)
    if align is not None: p.alignment=align
    p.paragraph_format.widow_control=True
    if bold_prefix and text.startswith(bold_prefix):
        p.add_run(bold_prefix).bold=True; p.add_run(text[len(bold_prefix):])
    else:
        r=p.add_run(text); r.italic=italic
    if style=='Normal': p.alignment=WD_ALIGN_PARAGRAPH.JUSTIFY
    return p

def title(text):
    p=doc.add_paragraph(style='Heading 1'); p.paragraph_format.page_break_before=True
    p.alignment=WD_ALIGN_PARAGRAPH.LEFT; p.add_run(text.upper()); return p

def sub(text):
    return para(text,'Heading 2')

def table(headers, rows, widths=None, font_size=9):
    t=doc.add_table(rows=1, cols=len(headers)); t.style='Table Grid'; t.alignment=WD_TABLE_ALIGNMENT.CENTER
    t.autofit=False
    for j,h in enumerate(headers):
        c=t.rows[0].cells[j]; c.text=h; c.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER
        shade=OxmlElement('w:shd'); shade.set(qn('w:fill'),'E6F0EC'); c._tc.get_or_add_tcPr().append(shade)
        for p in c.paragraphs:
            p.paragraph_format.space_after=Pt(2)
            for r in p.runs: r.bold=True; r.font.name='Times New Roman'; r.font.size=Pt(font_size)
    trPr=t.rows[0]._tr.get_or_add_trPr(); rep=OxmlElement('w:tblHeader'); rep.set(qn('w:val'),'true'); trPr.append(rep)
    for row in rows:
        cells=t.add_row().cells
        for j,val in enumerate(row):
            cells[j].text=str(val); cells[j].vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER
            for p in cells[j].paragraphs:
                p.paragraph_format.space_after=Pt(2); p.paragraph_format.line_spacing=1.0
                for r in p.runs: r.font.name='Times New Roman'; r.font.size=Pt(font_size)
    if widths:
        for row in t.rows:
            for j,w in enumerate(widths): row.cells[j].width=Inches(w)
    doc.add_paragraph().paragraph_format.space_after=Pt(1)
    return t

def caption(text):
    p=para(text,align=WD_ALIGN_PARAGRAPH.CENTER)
    p.paragraph_format.keep_with_next=True
    for r in p.runs: r.bold=True; r.font.size=Pt(9)
    return p

def page_break():
    p=doc.add_paragraph(); p.paragraph_format.space_after=Pt(0); p.add_run().add_break(WD_BREAK.PAGE)
    return p

# FRONT MATTER
p=para('INTERIM REPORT ABSTRACT','Heading 1',WD_ALIGN_PARAGRAPH.CENTER)
p.paragraph_format.space_before=Pt(8)
para('Small businesses often manage sales, expenses, customers, and unpaid invoices across separate records. This project develops a web-based accounting system that brings these routine activities into one interface and presents a concise view of financial performance. The current implementation uses HTML, CSS, and JavaScript in the browser, a Python Flask server for application logic and API requests, and SQLite for persistent relational storage. The system supports account registration and authentication, business-scoped records, income and expense management, customer management, invoice creation, payment tracking, and dashboard summaries. It also provides CSV exports and PDF generation for invoices and financial summaries. Monetary values are stored as integer kuruş, and database constraints are used to protect key relationships. The dashboard presents monthly and annual financial information with theme-aware inline SVG charts. Development has focused on implementing the core workflows and connecting them through the server and database. The repository also contains automated tests for major API areas; executing and documenting the final verification results, improving usability, and reviewing deployment and security settings remain work for the next project stage. The application is an educational prototype and is not intended to replace certified accounting or tax software.')
p=para('Keywords: online accounting system, small business, Flask, SQLite, invoice management','Normal')
p.paragraph_format.space_before=Pt(8)
page_break()
para('CONTENTS','Heading 1',WD_ALIGN_PARAGRAPH.CENTER)
contents_rows=[
('Interim Report Abstract','i'),('Contents','ii'),('Abbreviations and Symbols','iii'),('List of Tables','iv'),('List of Figures','v'),
('1. Project Introduction','1'),('2. Relevant Studies and Literature Review','2'),('3. Project Materials and Methods','3'),('4. Current State of the Project','5'),('5. Future Improvements','6'),('Acknowledgements','7'),('References','8'),('About the Authors and Author Contributions','9'),('Appendices','10')]
toc=table(['Section','Page'],contents_rows,[5.7,0.7],9)
page_break()
para('ABBREVIATIONS AND SYMBOLS','Heading 1',WD_ALIGN_PARAGRAPH.CENTER)
table(['Abbreviation','Meaning'],[
('API','Application Programming Interface'),('CRUD','Create, Read, Update, Delete'),('CSV','Comma-Separated Values'),('DB','Database'),('HTML','HyperText Markup Language'),('HTTP','Hypertext Transfer Protocol'),('JSON','JavaScript Object Notation'),('PDF','Portable Document Format'),('SPA','Single-Page Application'),('SQL','Structured Query Language'),('SVG','Scalable Vector Graphics'),('UI','User Interface'),('UX','User Experience'),('WSGI','Web Server Gateway Interface')],[1.5,4.9],9)
page_break()
para('LIST OF TABLES','Heading 1',WD_ALIGN_PARAGRAPH.CENTER)
list_tables=table(['Table','Page'],[('Table 3.1. Main technologies','3'),('Table 3.2. Core database entities','4'),('Table 4.1. Implemented modules','5'),('Table 5.1. Planned improvements','6'),('Table A.1. Project directory overview','10')],[5.7,0.7],9)
page_break()
para('LIST OF FIGURES','Heading 1',WD_ALIGN_PARAGRAPH.CENTER)
list_figures=table(['Figure','Page'],[('Figure 3.1. High-level system architecture','3')],[5.7,0.7],9)

# main section starts after this retained section break; note first main heading element for repositioning.
main_first=None

# SECTION 1
main_first=title('1. Project Introduction')
sub('1.1. Background and Problem Definition')
para('Small enterprises need to record money received and money spent, keep customer details, and follow invoices until they are paid. When these records are maintained in separate spreadsheets or notebooks, owners may need to repeat data entry and manually combine figures before reviewing their position. A compact web application can bring these activities together and make routine records easier to search and summarize. The project addresses this need through a browser-based accounting panel designed around common small-business workflows.')
sub('1.2. Project Aim and Objectives')
para('The aim is to design and implement an accessible online accounting system that organizes a small business’s operational financial records and presents useful summaries. The objectives are to provide authenticated user access; record categorized income and expenses; manage customer details; create invoices with multiple line items; record partial or full payments; calculate balances and payment status; visualize selected-period and annual activity; and export data in formats that can be reviewed outside the application. The design also aims to keep each account’s records associated with its own business identifier.')
sub('1.3. Scope and Limitations')
para('The current scope covers the application’s user interface, Flask API, SQLite database, core accounting workflows, dashboard, and report generation. The application uses Turkish lira as its currency and presents amounts as currency values while storing them as integer kuruş. The project is an educational prototype. It does not claim to meet statutory e-invoicing, tax filing, audit, or certified accounting requirements. A production deployment would require additional operational, security, backup, and compliance work.')
sub('1.4. Report Structure')
para('Section 2 reviews the technical documentation that informed the design. Section 3 describes the technologies, architecture, data model, and development approach. Section 4 records the current implementation state and the available verification work. Section 5 sets out the remaining improvements. References and supporting appendices follow the main discussion.')

# SECTION 2
title('2. Relevant Studies and Literature Review')
sub('2.1. Web Application Framework and Request Handling')
para('Flask is a Python web framework that maps incoming requests to application functions and can return HTML or structured responses. Its official Quickstart describes route definitions, request handling, templates, sessions, and response behavior (Pallets Projects, n.d.). These mechanisms suit a small application whose browser interface communicates with a server through focused API endpoints. In this project, the Flask layer performs input validation, authentication checks, database operations, and report generation while the browser handles navigation and interaction.')
sub('2.2. Relational Storage and Data Integrity')
para('SQLite is an embedded relational database that stores data in tables and supports transactions. Its documentation explains that transactions group operations so that a set of changes can be committed or rolled back as a unit (SQLite, n.d.-a). SQLite also supports foreign-key constraints to express relationships and prevent invalid references, although applications must enable foreign-key enforcement for each connection (SQLite, n.d.-b). These properties are useful for linking users, businesses, categories, transactions, customers, invoices, invoice items, and payments. The project enables foreign keys and uses additional uniqueness and check constraints for important business rules.')
sub('2.3. Password Storage')
para('A user password should not be stored as readable text. OWASP’s Password Storage Cheat Sheet recommends storing passwords with a password-hashing function designed to make guessing more expensive, together with a salt and suitable parameters (OWASP Foundation, n.d.). The project stores PBKDF2-HMAC-SHA256-derived password values rather than raw passwords. The implementation’s hashing parameters should be reviewed as part of the final security pass, and session configuration, transport security, abuse controls, and secret management should also be considered before any public deployment.')
sub('2.4. Browser-Based Charts')
para('Scalable Vector Graphics (SVG) are resolution-independent vector graphics that can be described in markup and manipulated by browser code (Mozilla, n.d.). This makes SVG a practical option for lightweight dashboard charts that need to resize with the page and respond to theme colors. The project currently draws its dashboard charts with inline SVG. This approach avoids adding a separate charting dependency for the current set of visualizations, while a dedicated chart library could be evaluated later if interaction or chart complexity grows.')
sub('2.5. Design Implications')
para('The reviewed documentation supports four design choices: keep request handling and validation on the server; express data relationships and constraints in the relational schema; store passwords using a salted password-hashing process; and use browser-native graphics for the current dashboard. These references are technical guidance rather than evidence from a formal user study. Usability and performance conclusions therefore require later evaluation with realistic scenarios and users.')

# SECTION 3
title('3. Project Materials and Methods')
sub('3.1. System Architecture')
para('The application is organized into a browser interface, a Flask server, a relational SQLite database, and a report-generation component. JavaScript sends requests to the server and updates the visible modules. The server checks the active session, validates submitted data, applies business rules, and reads or writes account-scoped database records. ReportLab generates PDF documents, while CSV endpoints provide spreadsheet-compatible downloads.')
p=doc.add_paragraph(); p.alignment=WD_ALIGN_PARAGRAPH.CENTER; p.paragraph_format.keep_with_next=True
p.add_run().add_picture(str(DIAGRAM),width=Inches(6.2))
caption('Figure 3.1. High-level architecture of the Online Accounting System.')
sub('3.2. Technologies and Tools')
caption('Table 3.1. Main technologies used in the current implementation.')
table(['Layer','Technology','Role in the project'],[
('Browser interface','HTML, CSS, JavaScript','Page structure, responsive styling, theme control, module navigation, form interaction, and SVG charts.'),
('Web server','Python and Flask','Routes, API responses, authentication, validation, database access, and report endpoints.'),
('Persistent storage','SQLite','Relational records, uniqueness and check constraints, foreign-key relationships, and transactional updates.'),
('Document output','ReportLab and CSV','Invoice and financial-summary PDFs; UTF-8 CSV exports compatible with spreadsheet applications.'),
('Development and verification','Python unittest modules','Automated checks are present for authentication, transactions, security, customers, invoices, dashboard, reports, and seed data.')],[1.15,1.45,3.7],8.5)
sub('3.3. Data Model')
para('The schema contains eight principal tables. A user belongs to a business record, and business identifiers scope the accounting records returned to that session. Categories identify the type of transaction; composite foreign keys connect a transaction to a category belonging to the same business and of the same income or expense type. Customers are linked to invoices through business-scoped keys. Each invoice can have multiple invoice items and multiple payments. A payment can also reference the income transaction created when the payment is recorded. These relationships help the application keep customer, invoice, payment, and transaction data consistent.')
caption('Table 3.2. Core database entities and their purpose.')
table(['Entity','Purpose and key relationships'],[
('businesses','Stores the business identity and TRY currency setting.'),('users','Stores a unique username, password hash, and the associated business identifier.'),('categories','Stores business-specific income and expense categories.'),('transactions','Stores positive integer-kuruş amounts, category, type, date, and description.'),('customers','Stores customer or organization name and optional email and phone.'),('invoices','Stores invoice number, customer, issue and due dates, and payment status.'),('invoice_items','Stores invoice descriptions, quantities, and unit amounts.'),('invoice_payments','Stores payment amounts and dates; may link to the corresponding income transaction.')],[1.45,4.85],8.5)
sub('3.4. Development Method')
para('Development has proceeded in small feature increments. Requirements were first translated into interface sections and API operations. The database schema was then used to establish the records and constraints needed by each workflow. Browser forms and views were connected to Flask endpoints, after which dashboard summaries and exports were added on top of stored data. This incremental approach allowed the interface, server, and database to evolve together as the project requirements expanded.')
sub('3.5. Data Handling and Validation')
para('The server validates user input before database writes. Database-level constraints provide a second layer for fields such as positive monetary amounts, non-empty names and descriptions, allowed transaction and invoice statuses, and unique usernames or invoice numbers within a business. Monetary values are represented as integer kuruş to avoid floating-point rounding in stored totals. Invoice totals are derived from line items, while the outstanding balance is calculated from recorded payments. When a payment is entered, the system records the payment and its associated income transaction so that cash receipts appear in financial activity.')

# SECTION 4
title('4. Current State of the Project')
para('At the time of this interim report, the application has a working browser interface served through the Flask application and backed by the SQLite schema. The principal modules described below are represented in the codebase. The project remains under development; the presence of a feature in the code should not be taken as evidence of a completed production deployment or a formal usability evaluation.')
caption('Table 4.1. Implemented application modules.')
table(['Module','Current capability'],[
('Authentication','Account registration, login, logout, username validation, and PBKDF2-SHA256 password hashing.'),
('Dashboard','Period selectors, financial summary cards, twelve-month income and expense comparison, expense category breakdown, recent transactions, and pending invoices.'),
('Income and expenses','Create, edit, delete, categorize, search, and filter transaction records.'),
('Customers','Search, add, update, and remove customer records through a dedicated module.'),
('Invoices and payments','Create invoices with line items, view details, track due dates and balances, record partial payments, and inspect payment history.'),
('Reports and preferences','Export transaction and invoice lists to CSV, download invoice and summary PDFs, and retain light or dark theme preference in the browser.')],[1.45,4.85],8.5)
sub('4.1. Authentication and Account Separation')
para('Users can register and sign in through the account interface. Usernames are checked for uniqueness and passwords are stored as derived hashes. Each user session is associated with a business identifier, and the API uses that identifier to scope account data. This supports the project’s goal of keeping one user’s records separate from another user’s records within the application model.')
sub('4.2. Financial and Customer Workflows')
para('Income and expense records can be created, edited, categorized, filtered, and removed. The customer module provides a searchable table and forms for creating or editing customer details. The invoice workflow combines a selected customer with dated invoice details and one or more description, quantity, and unit-price items. The interface recalculates totals as line values change. Payments can be entered against an invoice, including partial payments; the remaining balance and status follow the recorded amounts.')
sub('4.3. Dashboard and Exports')
para('The dashboard summary endpoint returns period-based values for the interface, including income, expenses, the net difference, an annual monthly series, and an expense category breakdown. The browser renders these data as theme-aware inline SVG visualizations. The dashboard also includes compact recent-activity and pending-invoice views. CSV downloads support spreadsheet review, and ReportLab is used to generate invoice and summary PDFs.')
sub('4.4. Verification Status')
para('Automated test modules are present for authentication and transactions, security, customer operations, invoices, dashboard summaries, reports, and demo data. The final project pass should run the complete test suite from a clean database, record the results, and manually verify the key workflows in a browser. No test result is reported here because this interim report documents the codebase state rather than a fresh execution of those checks.')

# SECTION 5
title('5. Future Improvements for the Project')
para('The remaining work should prioritize correctness and clarity before adding optional features. The items below are proposed next steps for the final project stage; their completion has not yet been claimed.')
caption('Table 5.1. Proposed next steps.')
table(['Priority','Improvement','Completion evidence'],[
('1','Run the full automated suite and resolve failures.','Record the command, environment, and test outcome; repeat against a clean database.'),
('2','Perform end-to-end checks for registration, login, customer and invoice workflows, partial payments, and exports.','Confirm expected success and error states in the browser and verify persisted records.'),
('3','Review security and deployment configuration.','Check session cookie settings, secret handling, request validation, password-hash parameters, and production server setup.'),
('4','Improve accessibility and responsive behavior.','Check keyboard use, labels, contrast, chart descriptions, and layouts at narrow screen widths.'),
('5','Improve reporting and data backup guidance.','Check currency/date formatting in exported documents and document a repeatable backup and restore procedure.'),
('6','Conduct a short usability review with representative users.','Collect task-based feedback and prioritize changes based on observed friction.')],[0.75,2.75,2.8],8.2)
para('The system’s present scope is deliberately focused on recording and summarizing routine business activity. Further work may consider recurring expenses, configurable tax fields, invoice numbering settings, audit history, multi-user roles within one business, and deployment automation. These additions should be assessed against the course requirements and implemented only after the existing flows are verified. Any production use would also require a separate review of legal, tax, security, privacy, and operational requirements.')

# acknowledgements, references, contribution page, appendices
p=title('Acknowledgements'); p.paragraph_format.page_break_before=True
para('The authors thank the CEN317 course instructor for defining the project brief and providing academic guidance during the design and implementation process. The project is being developed as a team exercise within the Department of Computer Engineering at Çukurova University.')

title('References')
para('Mozilla. (n.d.). SVG: Scalable Vector Graphics. MDN Web Docs. https://developer.mozilla.org/en-US/docs/Web/SVG',italic=False)
para('OWASP Foundation. (n.d.). Password storage cheat sheet. OWASP Cheat Sheet Series. https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html')
para('Pallets Projects. (n.d.). Quickstart. Flask documentation. https://flask.palletsprojects.com/en/stable/quickstart/')
para('SQLite. (n.d.-a). Transaction. https://www.sqlite.org/lang_transaction.html')
para('SQLite. (n.d.-b). SQLite foreign key support. https://www.sqlite.org/foreignkeys.html')

# Separate author details from the deliberately blank student identities on the cover.
title('About the Authors and Author Contributions')
para('Complete this section with the names, student numbers, and verified contributions of each team member before the final submission. The interim report leaves these personal details blank as requested.')
table(['Student name and number','Contribution to be completed by the team'],[
('',''),('',''),('','')],[2.35,3.95],9)

title('Appendices')
sub('Appendix A. Project Directory Overview')
para('The following directory summary identifies the main implementation files and supporting materials available in the project repository.')
caption('Table A.1. Project directory overview.')
table(['Path','Purpose'],[
('index.html, login.html','Accounting interface and authentication views.'),('app.js, styles.css','Client-side interactions, module routing, themes, and responsive presentation.'),('server.py','Flask routes, authentication, validation, database operations, and reporting endpoints.'),('database/schema.sql','Relational schema and integrity constraints.'),('database/init_db.py, seed_demo.py','Database initialization and optional demonstration data.'),('docs/api.md, panel-taslagi.md','API reference and dashboard behavior/design notes.'),('tests/','Automated test modules for application areas.'),('requirements.txt','Python package requirements.')],[2.3,4.0],8.5)
sub('Appendix B. Main Data Flow')
para('A typical income or expense entry begins in a browser form. JavaScript submits the values to a Flask endpoint, the server validates the session and fields, and SQLite stores the record with its business identifier and category reference. The dashboard endpoint aggregates stored rows for the requested period. For an invoice payment, the server also updates the payment history and creates the associated income record. CSV or PDF requests read the corresponding stored records and return a downloadable report.')

# Find the newly generated content and restore the front-matter/main-text section boundary.
children=list(body)
# Remove any accidental old body nodes that survived after the retained cover section break.
# The generated nodes follow the cover break; main_first marks the first section of the Arabic-numbered report.
main_elem=main_first._p
# The old section break is currently absent; insert its original XML immediately before the first main heading.
main_elem.addprevious(second_break)
# Ensure the preserved final section properties remain the final body child.
if body[-1] is not final_sectpr:
    body.remove(final_sectpr); body.append(final_sectpr)

# Apply consistent table alignment and remove empty paras introduced by the old template after the cover.
for t in doc.tables:
    t.alignment=WD_TABLE_ALIGNMENT.CENTER
# Metadata
props=doc.core_properties
props.title='Online Accounting System — Interim Report'
props.subject='CEN317 Engineering Design Interim Report'
props.author=''
props.keywords='Online Accounting System, Flask, SQLite, accounting, invoice management'

doc.save(str(OUT))
print(f'Created {OUT}')
print(f'Paragraphs: {len(doc.paragraphs)}, tables: {len(doc.tables)}, sections: {len(doc.sections)}')




