import requests
urls = [
    'https://archives.nseindia.com/content/indices/ind_nifty500list.csv',
    'https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv',
    'https://www.nseindia.com/content/indices/ind_nifty500list.csv',
    'https://www1.nseindia.com/content/indices/ind_nifty500list.csv',
]
for url in urls:
    print('URL:', url)
    try:
        r = requests.get(url, headers={'User-Agent':'Mozilla/5.0'}, timeout=30)
        print(' status', r.status_code)
        print(' content-type', r.headers.get('Content-Type'))
        print(' len', len(r.content))
        print(' first 400 bytes:')
        print(r.content[:400])
    except Exception as e:
        print(' error', type(e).__name__, e)
    print('\n' + '-'*80 + '\n')
