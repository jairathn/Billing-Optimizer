#!/bin/bash
# mask.sh [width]: hides claim, check and claim-link numbers, days, diagnosis codes and clinicians' names in what a script prints
sed -E -e 's/^( *[-+] )[^:]*NPI (\[?NPI\]?|[0-9]{10}|<n>)/\1<name> NPI <n>/' -e 's/\b[A-Z0-9]{12,}\b/<id>/g; s/\b[A-Z]{2}[0-9]{2}[A-Z0-9]{5}\b/<bill>/g' \
  -e 's/(Rendering provider: ) *[^[]*NPI [0-9]{10}/\1<name> NPI <n>/g; s/(Rendering provider: )[A-Z][^N[]* NPI/\1<name> NPI/g; s/the clinician \([^)]*\)/the clinician (<name>)/g; s/NPI:? [0-9]{10}/NPI <n>/g' \
  -e 's/\b[0-9]{7,}\b/<n>/g; s/\b[A-Z]{1,4}[0-9]{6,}[A-Z0-9]*\b/<num>/g; s/trace \S+/trace <t>/g; s/trace number [A-Z0-9-]+/trace number <t>/g; s/claim number:? [A-Z0-9]*[0-9][A-Z0-9]{4,}/claim number <num>/g; s/ending [0-9A-Z]{3,5}/ending <x>/g; s/20[0-9]{2}-[0-9]{2}-[0-9]{2}/<day>/g' \
  -e 's/\b(January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Oct|Nov|Dec) [0-9]{1,2}(, 20[0-9]{2})?\b/<\1>/g; s/\b[A-Z][0-9][0-9A-Z]\.[0-9A-Z]{1,4}\b/<dx>/g' | cut -c1-${1:-300}
