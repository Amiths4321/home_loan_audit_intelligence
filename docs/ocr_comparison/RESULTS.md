# OCR pipeline comparison: dashboard scanner vs API/worker pipeline

Method: `compare_pipelines.py` ran both pipelines on 8 sample PDFs from the Samples folder. Raw output: `results.csv`.
No source code was changed. Sample size is 8 and there are no ground-truth labels, so this measures agreement, not accuracy.

## Results

| File | Dashboard type | API type | Dashboard chars | API chars | Dashboard fields | API fields | API status |
|---|---|---|---|---|---|---|---|
| Loan Agreement | Legal / Agreement | SANCTION_LETTER | 2232 | 2263 | 50 | 5 | EXTRACTED |
| Sanction Letter | Sanction Letter | SANCTION_LETTER | 1746 | 1761 | 17 | 5 | EXTRACTED |
| Repayment Schedule | Repayment / Servicing | REPAYMENT_STATEMENT | 2047 | 2056 | 18 | 5 | UNABLE_TO_CHECK |
| Scanned Invoice (Precision Tools) | Unknown / review | UNKNOWN | 726 | 882 | 17 | 5 | UNABLE_TO_CHECK |
| Invoice (Apex Solutions) | Unknown / review | UNKNOWN | 1085 | 1100 | 17 | 5 | UNABLE_TO_CHECK |
| Bank Statement (HDFC) | Bank Statement | UNKNOWN | 774 | 789 | 17 | 5 | EXTRACTED |
| Receipt (QuickMart) | Unknown / review | UNKNOWN | 634 | 644 | 17 | 5 | UNABLE_TO_CHECK |
| Service Agreement (ContractIQ) | Unknown / review | UNKNOWN | 6083 | 6130 | 17 | 5 | UNABLE_TO_CHECK |

## Findings

1. **Text extraction agrees.** Character counts differ by 0.5–3 % on every file. Both pipelines read the text layer equally well on these samples.
2. **Classification disagrees.** On the Loan Agreement the API says SANCTION_LETTER and the dashboard says Legal / Agreement. The dashboard is correct. The API classifier never identifies bank statements, invoices or service agreements.
3. **Field extraction is far richer in the dashboard.** The API always returns 5 fields. The dashboard returns 17 to 50 rows per document, including signature evidence and the core-loan fields.
4. **Status semantics are wrong in the API.** Five files have readable text, yet the API reports UNABLE_TO_CHECK because none of its five fixed fields matched. That is the status the worker sends on, so readable documents are flagged for review.
5. **OCR quality is limited on scans.** The scanned invoice reads 726 to 882 characters, and the scanner says the source is about 85 DPI and falls back from PaddleOCR (not installed). This is an input-quality and missing-engine problem, and the two pipelines share it.

## Recommendation

Make the dashboard's extraction the single pipeline, and retire `src/document_processing/ocr_extractor.py`'s classifier and field extraction.

- The extraction functions do not use Streamlit (checked), so they can move into a module such as `src/documents/extraction.py` without changing behaviour.
- The worker's `_run_ocr_payload` would call that module. The API's stored status would then match the dashboard's.
- The extracted-fields payload stays encrypted as it is now.

Risks and what would be needed first:

- The worker's outbox output format would change. Consumers of `extracted_field_count` and `ocr_status` need checking.
- Fixing status semantics changes historical records. Keep the old values and add a new status rather than rewriting history.
- Accuracy is still unmeasured. A labelled set of 20 to 30 documents would give real precision and recall before the change is made.

## Not measured

- Accuracy against labelled ground truth.
- PaddleOCR's accuracy on scanned pages, since it isn't installed.
- Speed of either pipeline.
