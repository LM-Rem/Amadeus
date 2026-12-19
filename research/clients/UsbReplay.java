import java.io.BufferedReader;
import java.io.InputStreamReader;
import org.amadeus.preview.UsbClient;
import org.amadeus.preview.LeaseWatch;

public class UsbReplay {
    private static void check(boolean condition) {
        if (!condition) throw new AssertionError();
    }

    public static void main(String[] args) throws Exception {
        String code = new BufferedReader(new InputStreamReader(System.in)).readLine();
        UsbClient peer = new UsbClient(code, Integer.parseInt(args[0]));
        var snapshot = peer.call("sync",0,"","");
        check(snapshot.status.equals("snapshot") && snapshot.text.contains("明天有面试"));
        String key = "1234567890abcdef1234567890abcdef";
        check(peer.call("send",snapshot.version,key,"改到后天").status.equals("pending"));
        for (int i=0; i<100 && peer.call("result",0,key,"").status.equals("pending"); i++)
            Thread.sleep(20);
        check(peer.call("send",snapshot.version,key,"改到后天").status.equals("done"));
        var next = peer.call("sync",snapshot.version,"","");
        check(next.text.contains("改到后天") && next.version > snapshot.version);
        if (args.length > 1) {
            var pcm = peer.call("audio",next.version,"","");
            check(pcm.status.equals("audio") && pcm.audio.length > 1000);
            System.out.println("F1 PCM bytes " + pcm.audio.length);
        }
        LeaseWatch watch = new LeaseWatch();
        var lease = peer.call("take",next.version,"","");
        check(lease.status.equals("ok"));
        long epoch = lease.version;
        check(watch.grant(epoch,100,110));
        check(peer.call("beat",epoch,"","").status.equals("ok"));
        check(watch.renew(epoch,600,950));
        check(watch.valid(epoch,2599));
        check(!watch.valid(epoch,2600));
        check(!watch.renew(epoch,2550,2601));
        check(!watch.grant(epoch,2700,2701));
        check(!watch.grant(epoch+1,3200,5200));
        check(watch.grant(epoch+1,5300,5400));
        watch.stop();
        check(!watch.valid(epoch+1,5401));
        check(peer.call("release",epoch,"","").status.equals("ok"));
        check(peer.call("beat",epoch,"","").status.equals("stale"));
        System.out.println("USB Java/Python sync, retry, lease and timeout OK");
    }
}
