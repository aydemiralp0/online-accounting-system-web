# Artifact contract

## Request
Prepare an English interim report for the Online Accounting System project using the provided CEN317 Engineering Design Interim Report template. Leave all student names and student numbers blank. Preserve the source file unchanged.

## Reference
- Original: `C:\Users\HP\OneDrive\Desktop\CEN317_Engineering_Desing_interim_report.docx`
- Working copy: `C:\Users\HP\OneDrive\Desktop\web_projesi\docx_work\reference-template.docx`
- Original SHA256 confirmed from the working copy: `539ac9dfb0ce62c9b84283e80effa275c908afc15f284be554f4f7e1f8385aae`

## Deliverable
- `C:\Users\HP\OneDrive\Desktop\web_projesi\Online_Accounting_System_Interim_Report.docx`

## Design requirements
Retain the university cover identity, A4 page setup, existing header/footer/page-number system, institutional logos, and template's academic heading hierarchy. Remove instructional placeholders and all fake example data. Leave cover student identity fields blank. Use November 2026 and Adana on the cover. Report prose is clear, natural English and limited to verified project functionality. Include a concise abstract, keywords, project introduction, relevant technical literature, materials/method, current implementation state, future work, acknowledgements, references, contribution blanks, and appendices suitable for an interim report. Do not claim unverified deployment, user studies, or test execution.

## Source-grounded facts
The project is a small-business accounting web application built with HTML/CSS/JavaScript, Python Flask, SQLite, and ReportLab. Current features include account registration/login/logout, PBKDF2-SHA256 password hashing, business-scoped data isolation, income/expense records, customer CRUD and search, invoices and line items, payment tracking linked to income transactions, dashboard summaries/charts, light/dark themes, and CSV/PDF reports. The actual dashboard charts are rendered as inline SVG. SQLite stores monetary values as integer kuruş and uses relational foreign keys and constraints. Do not describe this as production-ready or legally compliant accounting software.

## Verification
Render the final DOCX with Microsoft Word to PDF, inspect every rendered page, ensure no template example text remains, verify blank student fields, inspect package integrity and page geometry, and compare source template hash before/after where possible. Keep QA intermediates in `docx_work`.
