#!/bin/bash
# to-jenkins provisioning — pinned Jenkins LTS 2.528.3.
# Runs ON the VM as root. Idempotent.
set -e
WAR=/opt/jenkins/jenkins.war
echo "== sha256 of downloaded war =="
sha256sum $WAR
echo "== starting jenkins headless =="
mkdir -p /opt/jenkins/home
export JENKINS_HOME=/opt/jenkins/home
# skip setup wizard — lab instance, no external exposure beyond bridge
cat > /opt/jenkins/init.groovy <<'GROOVY'
import jenkins.model.*
import hudson.security.*
def instance = Jenkins.getInstance()
def realm = new HudsonPrivateSecurityRealm(false)
realm.createAccount("admin","lab-admin-throwaway")
instance.setSecurityRealm(realm)
def strategy = new FullControlOnceLoggedInAuthorizationStrategy()
strategy.setAllowAnonymousRead(false)
instance.setAuthorizationStrategy(strategy)
instance.save()
GROOVY
mkdir -p $JENKINS_HOME/init.groovy.d
cp /opt/jenkins/init.groovy $JENKINS_HOME/init.groovy.d/
chown -R ubuntu:ubuntu /opt/jenkins
nohup java -jar $WAR --httpPort=8080 > /opt/jenkins/jenkins.log 2>&1 &
echo "started — waiting for init"
for i in $(seq 1 60); do
  curl -s -o /dev/null -w "%{http_code}" http://localhost:8080/login 2>/dev/null | grep -q 200 && { echo up; break; }
  sleep 5
done
