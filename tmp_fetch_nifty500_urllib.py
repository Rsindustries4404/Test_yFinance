import csv
import ssl
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError

urls = [
    'https://archives.nseindia.com/content/indices/ind_nifty500list.csv',
    'https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv',
    'https://www.nseindia.com/content/indices/ind_nifty500list.csv',
    'https://www1.nseindia.com/content/indices/ind_nifty500list.csv',
]

for url in urls:
    print('URL:', url)
    req = Request(url, headers={
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36',
        'Accept': 'text/csv,application/csv,text/plain,*/*;q=0.1',
        'Accept-Language': 'en-US,en;q=0.9',
        'Referer': 'https://www.nseindia.com/',
    })
    try:
        with urlopen(req, timeout=30, context=ssl.create_default_context()) as resp:
            status = resp.getcode()
            content_type = resp.headers.get('Content-Type')
            content = resp.read(1000)
            print(' status', status)
            print(' content-type', content_type)
            print(' first 1000 bytes:')
            print(content)
    except HTTPError as e:
        print(' HTTPError', e.code, e.reason)
    except URLError as e:
        print(' URLError', e.reason)
    except Exception as e:
        print(' Exception', type(e).__name__, e)
    print('\n' + '-'*80 + '\n')
