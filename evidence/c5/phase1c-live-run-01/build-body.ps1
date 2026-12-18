docker @compose config --quiet
if ($LASTEXITCODE) { throw 'Invalid live Compose configuration' }
docker volume create $env:C5_LIVE_VOLUME
if ($LASTEXITCODE) { throw 'Could not create volume' }
docker build -f topology/Dockerfile -t $c2 topology
if ($LASTEXITCODE) { throw 'C2 image build failed' }
docker build -f comparison/Dockerfile --build-arg "C2_IMAGE=$c2" -t $c3 comparison
if ($LASTEXITCODE) { throw 'C3 image build failed' }
docker @compose build exporter
if ($LASTEXITCODE) { throw 'Live exporter build failed' }
