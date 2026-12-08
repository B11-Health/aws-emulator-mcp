# Native SDK benchmark evidence

These JSON reports record local synthetic workloads run on AWS Emulator 1.0.322 using Boto3/Botocore 1.44.20. Both correct and intentionally defective variants were exercised. They record 13 positive assertions, 9 detected expected violations, and 8 resource-absence checks. The defective variants are considered successful negative controls only when their expected business violations are detected.

- [Logistics](logistics-final.json)
- [SaaS document isolation](saas-documents-final.json)

Reports include source hashes, assertions and observations. This is local integration evidence, not an AWS certification, production parity result or operating-system security sandbox. The application logic is synthetic; IAM authorization and actual deployment remain unverified.
