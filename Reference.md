# Creating an offline knowledge system

Create an offline knowledge system that provides important information for those who have no internet connection

Reference : Make a Tiny Computer Becomes a Private Emergency Library  
Phase 1 : USB Storage of information \- PASSIVE  
Phase 2 : bootable Linux USB that provides a simple user interface to the stored information  
Phase 3 : bootable Linux USB that turns any laptop or workstation into a WiFi accessible information server

# Reference : Make a Tiny Computer Become a Private Emergency Library

Collect the following:  
Browse : [https\://library.kiwix.org](https://library.kiwix.org)  
Direct Download : [https\://download.kiwix.org/zim/](https://download.kiwix.org/zim/)

These are the instructions to build a local, portable WiFi accessible server of information using a Raspberry Pi device and free downloadable

## Step 1: Decide What We Need Before Buying Storage

mini: A smaller edition with shortened article content  
nopic: Articles without pictures  
maxi: A larger edition with pictures and fuller content

Start with the smallest library we will actually finish, test, and maintain.  
A practical first build:

1. Wikipedia in your primary language, using a size that fits your card  
2. A medical or WikiMed collection  
3. WikiHow and iFixit, if available in the current catalog for your language  
4. Ready.gov, FEMA, or other emergency guides available as ZIM content  
5. A small educational or video collection for testing

*Catalogs change. Search by topic, language, and file size instead of copying filenames from an old tutorial.*

## Step 2: Flash Raspberry Pi OS Onto the Card

Install Raspberry Pi Imager on the Windows, Mac, or Linux computer. Insert the 512GB microSD card and select Raspberry Pi OS Lite, 64-bit as the operating system.

Official Raspberry Pi Imager instructions [https\://www\.raspberrypi.com/documentation/computers/getting-started.html\#imager-install](https://www.raspberrypi.com/documentation/computers/getting-started.html#imager-install)

1. Choose the correct Raspberry Pi model  
2. Select Raspberry Pi OS Lite, 64-bit  
3. Open OS customization and create the hostname, username, password, Wi-Fi details, and SSH access needed for setup.  
4. Select the correct microSD card as the storage destination.  
5. Confirm Write, then let Imager finish both writing and verification

Stop and confirm the destination before Write. Imager erases the selected storage device.

## Step 3: Install Internet-in-a-Box

Insert the finished card into the Raspberry Pi. For this installation, connect the Pi to the router with an Ethernet cable if possible, attach the correct power supply, and let Raspberry Pi OS boot.

Official Internet-in-a-Box installation guide [https\://github.com/iiab/iiab/wiki/IIAB-Installation](https://github.com/iiab/iiab/wiki/IIAB-Installation)

1. Sign in with the username and password created in Raspberry Pi Imager.Task 18  
2. Confirm the Pi can reach the internet before starting the IIAB installer.Task 19  
3. Follow IIAB's current one-line installer instructions and choose the install size that fits the project.Task 20  
4. Leave the Pi powered and connected while the installer adds the server software and Admin Console.Task 21  
5. Reboot when the official guide instructs us to do so.Task 22

If the installer reports a network interruption, use the troubleshooting and rerun guidance in the official IIAB page rather than starting the whole card over immediately.

## Step 4: Configure the Services We Actually Need

After IIAB finishes, open its Admin Console from a browser on the same network. The official guide lists the local addresses and current sign-in details.

Official IIAB server-configuration guide [https\://github.com/iiab/iiab/wiki/IIAB-Installation\#configure-the-server](https://github.com/iiab/iiab/wiki/IIAB-Installation#configure-the-server)

1. Change the default Admin Console password first.Task 23  
2. Choose the services, languages, and server options the family will actually use.Task 24  
3. Select Save Configuration.Task 25  
4. Select Install Configured Options.Task 26  
5. Watch the job status until it reports success, then reboot if required.Task 27

*Build the smallest reliable system that covers the family's real needs.*

## Step 5: Add Your Offline Content

Open the IIAB Admin Console and choose Install Content. Refresh the Kiwix catalog before selecting ZIM files, then add OpenStreetMap data, manuals, PDFs, local media, and other supported content.

Official IIAB Add Content instructions [https\://github.com/iiab/iiab/wiki/IIAB-Installation\#add-content](https://github.com/iiab/iiab/wiki/IIAB-Installation#add-content)  
*Pay attention to the available-space and required-space figures before starting several large downloads. A useful library is not one giant mystery file. It is a deliberate collection the family can actually search and understand.*

*For every resource below, decide why the family needs it, where the legal source lives, and how it will be tested with the internet disconnected.*

### General Knowledge, Repairs, Books, and Education

#### Wikipedia

Why: It gives us a searchable starting point across millions of subjects when the next problem is impossible to predict.  
\[https\://library.kiwix.org/\] Search: Wikipedia, English. Choose mini, nopic, or maxi.

#### WikiHow

Why: Its illustrated instructions turn a half-remembered idea into steps we can follow for repairs, shelter, food, sanitation, gardening, and daily problems.  
\[https\://library.kiwix.org/\] Search: WikiHow, English.

#### iFixit Repair Guides

Why: It preserves professional repair walkthroughs for electronics, appliances, vehicles, tools, and other equipment we may not be able to replace.  
\[https\://library.kiwix.org/\] Search: iFixit.

#### Project Gutenberg

Why: It adds tens of thousands of public-domain books for education, reference, morale, and long-term learning.  
\[https\://www\.gutenberg.org/\] or \[https\://library.kiwix.org/\] Search: Gutenberg.

#### TED Talks

Why: Selected talks can preserve visual lessons about farming, science, resilience, engineering, and extreme weather.  
\[https\://library.kiwix.org/\] Search: TED. Current topics and archive sizes vary.

#### Stack Exchange Q\&A

Why: Thousands of answered questions can help with sustainable living, the outdoors, electronics, mechanics, computing, and highly specific technical problems.  
\[https\://download.kiwix.org/zim/stack\_exchange/\] Choose only the communities useful to your plan.

#### Khan Academy Lite

Why: Offline courses and quizzes keep math, biology, history, and other education available if schools and normal learning platforms close.  
\[https\://learningequality.org/kolibri/\] Download Kolibri, then choose the free learning channels needed for the family's offline classroom.

### Crisis Response, Medicine, and Survival Skills

Ready.gov and FEMA  
Why: Official preparedness material covers weather, biohazards, home fires, evacuation, family planning, and other crisis scenarios.  
\[https\://www\.ready.gov/publications\] Download the PDFs you want. Also search Ready.gov in the Kiwix 

### Medical Wikis and Guides

Why: Medical references help us look up symptoms, medications, first aid, wound care, and clinical background when professional help is delayed.  
\[https\://library.kiwix.org/\] Search: medicine and WikiMed. Also Google: MedlinePlus downloadable medical guides and Red Cross first-aid manual PDF.

#### Survival Bookshelf

Why: Military survival manuals, hunting, trapping, foraging, shelter, and post-disaster cooking turn stored supplies into practical capability.  
\[https\://armypubs.army.mil/\] Search official field manuals. Also Google: public domain survival, foraging, trapping, and emergency cooking PDF.

#### Ky Furneaux Field Guides

Why: These guides cover fortifying a home, finding water, signaling, and rescue through material produced by a named survival expert.  
DIY alternative: Google free home-fortification, water-finding, emergency signaling, and rescue manuals from government or nonprofit sources.

#### Additional Information for Farming

Why: The public page names original ebooks about livestock for survival, woodland survival, and emergency communication.  
DIY alternative: Google public-domain livestock survival, woodland survival, and emergency communications manuals, then organize the best legal copies.

#### Only Available on Prepper Disk

Instant Answers by Prepper Disk  
Why: This curated fast-reference guide surfaces short, ad-free instructional videos that get straight to the action when every second counts.

DIY alternative: search YouTube for first aid, medical, repair, and survival demonstrations from universities, medical centers, and expert survivalists. Save only videos the owner permits us to download.

### Maps, Radio, and Emergency Communication

#### World Street Maps

Why: Prepper Disk uses OpenStreetMap data so we can study our position, compare roads, locate services, and navigate for ourselves without outside internet.  
\[https\://www\.openstreetmap.org/\] For a beginner-friendly phone version, install Organic Maps at \[https\://organicmaps.app/\] and download the needed regions.

#### National Park Maps

Why: Official park maps preserve trails, roads, boundaries, facilities, and terrain references for remote areas.  
\[https\://www\.nps.gov/subjects/gisandmapping/nps-maps.htm\] NPS provides 1,000+ free JPEG, PDF, and production maps.

#### RepeaterBook HAM Data

Why: Repeater data helps licensed radio users identify nearby repeaters when cell service is unavailable.  
\[https\://www\.repeaterbook.com/wiki/doku.php?id=repeaterbook\_app\] Install the official app and update its database while online. The stored repeater data then works offline.

#### Morse Code Decoder

Why: A decoder can turn audible or visible Morse signals into readable text when radio communication becomes harder to interpret.  
Google: open-source offline Morse audio decoder. Install one locally and test it in airplane mode before adding it to the emergency kit.

#### Emergency Phrase Translator

Why: A focused phrase tool helps communicate urgent needs across several languages without depending on cloud translation.  
\[https\://support.google.com/translate/answer/6142473\] Download the needed offline language packs, then save a separate PDF of essential medical and emergency phrases.

## Parts

[https\://www\.amazon.com/SANDISK-512GB-Ultra-microSD-UHS-I/dp/B0G8LB9CTW/](https://www.amazon.com/SANDISK-512GB-Ultra-microSD-UHS-I/dp/B0G8LB9CTW/)

# Phase 1 \- USB Storage of information

# Phase 2 : bootable Linux USB that provides a simple user interface to the stored information

# Phase 3 : bootable Linux USB that turns any laptop or workstation into a WiFi accessible information server